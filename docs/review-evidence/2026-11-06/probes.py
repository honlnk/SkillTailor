import ast, asyncio, copy, datetime as dt, json, os, sys, threading, subprocess
from pathlib import Path
from types import SimpleNamespace as NS
from unittest.mock import patch
from contextlib import ExitStack
from decimal import Decimal

ROOT=Path(__file__).resolve().parents[3]
os.chdir(ROOT/'backend'); sys.path.insert(0,str(ROOT/'backend'))
blocked=[]
def deny(*a,**k):
    blocked.append('settings-or-db'); raise RuntimeError('real settings/database forbidden')
def audit(event,args):
    if event=='open' and isinstance(args[0],(str,bytes,os.PathLike)) and Path(os.fsdecode(args[0])).name.lower().startswith('.env'):
        blocked.append('env-file'); raise RuntimeError('environment file forbidden')
    if event=='socket.connect':
        f=sys._getframe(1)
        while f:
            if f.f_code.co_name=='socketpair' and Path(f.f_code.co_filename).name=='socket.py': return
            f=f.f_back
        blocked.append('network'); raise RuntimeError('network forbidden')
sys.addaudithook(audit)
import app.infrastructure.config as cfg
cfg.get_settings=deny
import app.infrastructure.db as db
db.get_session_factory=deny; db.get_engine=deny
from sqlalchemy import select, update
from sqlalchemy.sql.dml import Update, Delete
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command, interrupt
from jsonschema import Draft202012Validator
from app.modules.skills import runner as sr, storage as ss, crud, contracts
from app.modules.conversations import service as cs, agent_runner as ar
from app.modules.runtime.workflow_validation import validation as val
from app.modules.models import usage_billing as ub
from app.modules.models.model_entry import PinnedModelConfig
from app.modules.agent import skill_tools as st, repository_tools as rt, loop
from app.modules.tools import query_database as qdb, authorization as auth, data_catalog
from app.modules.runtime_models import Run, UserQuestion, RunEvent
from app.infrastructure.errors import NotFoundError
from tests.test_skills_runner import _wf_confirm, _wf_lookup

results={}
def probe(name):
    def deco(fn):
        try: results[name]={'ok':True,'evidence':fn()}
        except Exception as e: results[name]={'ok':False,'error':type(e).__name__+': '+str(e)}
        return fn
    return deco
class Result:
    def __init__(self,value=None): self.value=value
    def scalar_one(self): return self.value
    def scalar_one_or_none(self): return self.value
    def first(self): return self.value
    def scalars(self): return self
    def all(self): return self.value
    def __iter__(self): return iter(self.value or [])
class Session:
    def __init__(self,values=()): self.values=iter(values); self.commits=0; self.statements=[]
    def execute(self,stmt): self.statements.append(stmt); return Result(next(self.values,None))
    def commit(self): self.commits+=1
    def close(self): pass
    def flush(self): pass
    def rollback(self): pass
    def add(self,obj): pass

@probe('02_chain_stop')
def p02():
    r=NS(id='r',status='waiting_user',owner_user_id='u')
    out={}
    for statuses in [('open',),('answered','open')]:
        s=Session([[NS(status=x,owner_user_id='u') for x in statuses],r])
        with patch.object(cs,'load_conversation',return_value=NS()),patch.object(cs,'_active_run',return_value=r),patch.object(cs,'_cancel_locked_run',return_value='cancelled'),patch.object(cs,'_cancel_child_runs',return_value={}):
            try: value=cs._stop_conversation(s,conversation_id='c',owner_user_id='u')['status']
            except cs.StopRejected: value='StopRejected'
        out[','.join(statuses)]=value
    assert out=={'open':'cancelled','answered,open':'StopRejected'}
    return out

@probe('03_model_pinned_fixed')
def p03():
    def conf(tag): return PinnedModelConfig(provider_id='p',provider_name='synthetic',revision_id=tag,revision_no=1,base_url='https://example.invalid',model='synthetic',timeout_ms=10,max_retries=0,price_revision_id='price-'+tag)
    s=Session(); old=NS(model_pinned=None,owner_user_id='u',id='r')
    with patch.object(ar,'pin_current_config',return_value=conf('A')): ar._ensure_run_pinned(s,old)
    old.model_pinned=json.loads(json.dumps(old.model_pinned))
    fresh=NS(model_pinned=None,owner_user_id='u',id='r2')
    with patch.object(ar,'pin_current_config',return_value=conf('B')) as resolver:
        ar._ensure_run_pinned(s,old); ar._ensure_run_pinned(s,fresh)
        assert resolver.call_count==1
    with patch.object(db,'get_session_factory',return_value=lambda:None),patch.object(ar,'make_metered_chat',side_effect=lambda factory,**kw: kw['pinned']):
        restored=ar._default_chat_factory(actor=None,run=old,tools=[])
    assert restored.revision_id=='A' and restored.price_revision_id=='price-A' and fresh.model_pinned['revision_id']=='B'
    return {'restored_revision':restored.revision_id,'restored_price':restored.price_revision_id,'new_revision':fresh.model_pinned['revision_id']}

@probe('04_token_contradiction')
def p04():
    out=[]
    price=ub.PriceSnapshot('synthetic','USD',1000,'uniform',Decimal(1),Decimal(1))
    for field in ['prompt_tokens','completion_tokens']:
        u=ub.normalize_usage({field:200,'total_tokens':50},protocol='deepseek_chat',final=True)
        c=ub.calculate_cost(u,price)
        assert c.known_amount and c.known_amount.decimal()=='0.2' and 'total_mismatch' not in u.issues
        out.append({'field':field,'issues':u.issues,'known':c.known_amount.decimal()})
    return out

@probe('07_output_contract')
def p07():
    result=qdb._build_result([{'id':1}],effective_limit=10,effective_offset=0,total_available=None).model_dump()
    errors=list(Draft202012Validator(contracts.query_database_contract().output_schema).iter_errors(result))
    assert errors and result['page']['total_available'] is None
    return {'page':result['page'],'error_paths':[list(e.path) for e in errors]}

@probe('06_concurrent_terminal_reconcile')
def p06():
    from app.modules import worker
    from app.modules.runtime import records
    barrier=threading.Barrier(2); lock=threading.Lock(); events=[]
    class QuerySession(Session):
        def execute(self,stmt):
            class Rows:
                def all(self): barrier.wait(timeout=5); return [('r6','succeeded')]
            return Rows()
    class EventSession(Session):
        def __init__(self): super().__init__();lock.acquire();self.pending=None
        def execute(self,stmt): return Result(max((e.sequence for e in events),default=0))
        def add(self,obj): self.pending=obj
        def commit(self): events.append(self.pending)
        def close(self): lock.release()
    failures=[]
    def run():
        try: worker.reconcile_run_finished_events()
        except Exception as e: failures.append(str(e))
    with patch.object(worker,'get_session_factory',return_value=QuerySession),patch.object(records,'_new_session',side_effect=EventSession):
        threads=[threading.Thread(target=run) for _ in range(2)]
        for t in threads:t.start()
        for t in threads:t.join(timeout=8)
    assert not failures and len(events)==2
    return {'same_run_completion_events':len(events),'sequences':[e.sequence for e in events]}

@probe('08_save_validation_detail')
def p08():
    wf=_wf_lookup(); wf['nodes'][0]['next']='missing-node'
    issues=val.validate_workflow(wf,tool_contracts=contracts.tool_contracts())
    try: ss.validate_file_set({'SKILL.md':'# Synthetic','workflow.json':json.dumps(wf)})
    except ss.SkillFileRejected as e:
        assert any(i.reason for i in issues) and e.detail is None
        return {'original_reason':issues[0].reason,'message':e.message,'detail':e.detail}
    raise AssertionError('expected rejection')

@probe('09_concurrent_draft')
def p09():
    wf=json.dumps(_wf_lookup()); a={'SKILL.md':'# draft A','workflow.json':wf}; b={**a,'SKILL.md':'# draft B'}
    skill=NS(id='s',owner_user_id='u',draft_files=a,draft_updated_at=None)
    s=Session(); published={}; interleaved=False
    def getskill(session,skill_id,for_update=False):
        nonlocal interleaved
        if for_update and not interleaved:
            interleaved=True
            crud.save_draft(s,actor_user_id='u',skill_id='s',files=b)
        return skill
    def insert(session,row,info,**kw):
        published.update(info.files); return NS(id='rev')
    with patch.object(ss,'get_owned_skill',return_value=skill),patch.object(ss,'_get_skill',side_effect=getskill),patch.object(ss,'_insert_revision',side_effect=insert):
        crud.save_revision_from_draft(s,actor_user_id='u',skill_id='s')
    assert interleaved and published['SKILL.md']=='# draft A' and skill.draft_files is None
    return {'published':published['SKILL.md'],'new_B_saved':interleaved,'remaining_draft':skill.draft_files}

@probe('10_optional_reject_compile')
def p10():
    wf=_wf_confirm(); del wf['nodes'][0]['on_reject']; wf['nodes']=wf['nodes'][:2]
    issues=val.validate_workflow(wf,tool_contracts=contracts.tool_contracts()); assert not issues
    ctx=NS(definition=wf,run_id='r',actor_user='u',contracts=contracts.tool_contracts())
    try: sr.build_app(InMemorySaver(),ctx)
    except KeyError as e: assert e.args==('on_reject',); return {'validation_issues':0,'compile_error':str(e)}
    raise AssertionError('expected KeyError')

@probe('11_ask_replay')
def p11():
    node={'id':'ask','type':'ask_user','kind':'selection','question':'Synthetic?','response_schema':{'type':'string','enum':['yes']},'options':[{'value':'yes','label':'Yes'}],'routes':{'yes':'done'}}
    wf={'entry':'ask','nodes':[node,{'id':'done','type':'output','value':'ok'}]}
    ctx=NS(definition=wf,run_id='r11',actor_user='u',contracts={},snapshot=NS(content_hash='synthetic'))
    questions={}; events=[]
    class QS(Session):
        def execute(self,stmt): return Result(max((q.sequence_no for q in questions.values()),default=0))
        def add(self,obj): questions[obj.id]=obj
    def answered(qid,value): questions[qid].status='answered'
    with patch.object(sr,'_new_session',side_effect=QS),patch.object(sr,'_cancel_requested',return_value=False),patch.object(sr,'record_step'),patch.object(sr,'event_exists',return_value=False),patch.object(sr,'emit_event',side_effect=lambda *a,**k:events.append((a[1],k['payload']['question_id']))),patch.object(sr,'_mark_question_answered',side_effect=answered):
        app=sr.build_app(InMemorySaver(),ctx); conf={'configurable':{'thread_id':'r11'}}
        state={'inputs':{},'steps':{},'path':[],'actor_user':'u'}
        app.invoke(state,conf)
        q1=next(iter(questions.values())); q1.status='answered'
        app.invoke(Command(resume='yes'),conf)
    assert len(questions)==2 and events[-1][1]!=q1.id
    return {'question_count':len(questions),'sequences':[q.sequence_no for q in questions.values()],'events':events}

@probe('12_cancel_self_lock')
def p12():
    trace=[]; held=False; counter=0
    class LockSession(Session):
        def __init__(self):
            super().__init__(); nonlocal counter; counter+=1; self.num=counter
        def execute(self,stmt):
            nonlocal held
            if self.num==1:
                held=True; trace.append('outer locks Run'); return Result(NS(status='running'))
            if isinstance(stmt,Update) and held:
                trace.append('inner UPDATE same Run before outer commit'); raise RuntimeError('detected self-wait')
            return Result([])
        def commit(self):
            nonlocal held
            if self.num==1: held=False
    with patch.object(sr,'_new_session',side_effect=LockSession),patch.object(sr,'_graph_values',return_value={'path':['ask']}):
        try: sr._finalize_cancelled('r12',NS())
        except RuntimeError as e: assert str(e)=='detected self-wait'; return trace
    raise AssertionError('expected self-wait')

@probe('13_tool_replay')
def p13():
    deleted=False; sessions=[]
    def delete(session,**kw):
        nonlocal deleted
        if deleted: raise NotFoundError('synthetic missing')
        deleted=True
    def sessionfactory():
        s=Session(); sessions.append(s); return s
    actor=auth.ActorScope('u',frozenset({1}),registered=True)
    with patch.object(st,'get_session_factory',return_value=sessionfactory),patch.object(crud,'delete_skill',side_effect=delete):
        manage=st.make_manage_workflows_executor(actor)
        def ask(*args): interrupt({'qid':'q'}); return 'answered'
        calls=[{'id':'same-delete','function':{'name':'manage_workflows','arguments':json.dumps({'action':'delete','skill_id':'s'})}},{'id':'ask','function':{'name':'ask_user','arguments':'{}'}}]
        from langgraph.graph import START,END,StateGraph
        g=StateGraph(loop.AgentState); g.add_node('tools',loop._tools_node({'manage_workflows':manage,'ask_user':ask},loop.AgentLimits(),None));g.add_edge(START,'tools');g.add_edge('tools',END)
        app=g.compile(checkpointer=InMemorySaver()); conf={'configurable':{'thread_id':'r13'}}
        app.invoke({'messages':[{'role':'assistant','tool_calls':calls}]},conf)
        final=app.invoke(Command(resume='yes'),conf)
    msg=next(m for m in final['messages'] if m.get('tool_call_id')=='same-delete')
    assert deleted and 'not_found' in msg['content']
    return {'original_delete_committed':sum(s.commits for s in sessions),'replayed_result':json.loads(msg['content'])}

@probe('14_draft_event_id')
def p14():
    events=[]; s=Session(); actor=auth.ActorScope('u',frozenset({1}),registered=True)
    with patch.object(st,'get_session_factory',return_value=lambda:s),patch.object(crud,'save_draft'),patch.object(ss,'get_owned_skill',return_value=NS(id='s',name='Synthetic')),patch.object(st,'_emit',side_effect=lambda run,kind,payload:events.append(payload)):
        out=json.loads(st.make_manage_workflows_executor(actor,emit_run_id='r14')('manage_workflows',json.dumps({'action':'save_draft','skill_id':'s','files':{'SKILL.md':'Synthetic'}}),'call14'))
    assert out['saved'] and s.commits==1 and 'skill_id' not in events[0]
    return {'result':out,'event':events[0]}

@probe('15_skill_answer_dispatch_fixed')
def p15():
    q=NS(id='q',run_id='r',owner_user_id='u',kind='confirmation',status='open')
    r=NS(id='r',conversation_id='c',owner_user_id='u',kind='skill_run',status='waiting_user')
    s=Session([q,r,q,r]); jobs=[]
    def enqueue(session,**kw): jobs.append(kw); return NS(id='job')
    with patch.object(cs,'get_actor_scope',return_value=NS()),patch.object(sr,'get_actor_scope',return_value=NS()),patch.object(sr,'enqueue_job_in_tx',side_effect=enqueue):
        out=cs._accept_conversation_answer(s,conversation_id='c',question_id='q',owner_user_id='u',answer='true')
    assert out['status']=='accepted' and jobs[0]['kind']=='skill_resume' and json.loads(jobs[0]['payload'])['answer'] is True
    return {'status':out['status'],'job_kind':jobs[0]['kind'],'commits':s.commits}

@probe('16_extra_fields')
def p16():
    issues=val._instance_issues({'name':'valid','typo':1},{'type':'object','properties':{'name':{'type':'string'}},'additionalProperties':False},'config')
    assert 'name' in issues[0].reason and 'typo' in issues[0].reason
    return issues[0].as_dict()

@probe('18_json_credentials')
def p18():
    out=[]
    for key in ['password','api_key','aws_secret_access_key']:
        value='SyntheticCredentialAbcdef987654321'
        files={'examples.json':json.dumps({key:value})}
        flags=__import__('app.modules.repository.screening',fromlist=['screen_upload_files'])
        json_flags=flags.screen_upload_files(files)
        match=flags.scan_credentials({'examples.json':key+'='+value})
        assert not json_flags and match
        out.append({'key':key,'json_accepted':True,'assignment_detected':len(match)})
    return out

@probe('17_unscoped_fixture_cleanup')
def p17():
    import tests.test_repository_storage as repo_test
    import tests.test_skills_storage as skill_test
    from app.modules.identity import service as ids
    out=[]
    for mod in (repo_test,skill_test):
        s=Session()
        with patch.object(mod,'get_session_factory',return_value=lambda:s),patch.object(ids,'create_user',side_effect=[(NS(id='u'),None),(NS(id='v'),None)]):
            gen=mod.users.__wrapped__(); next(gen)
            try:next(gen)
            except StopIteration:pass
        operations=[{'kind':type(stmt).__name__,'table':stmt.table.name,'has_where':bool(stmt._where_criteria)} for stmt in s.statements if isinstance(stmt,(Delete,Update))]
        assert any(not op['has_where'] for op in operations)
        out.append({'fixture':mod.__name__,'operations':operations})
    return out

@probe('19_share_confirmation')
def p19():
    from app.modules.repository import service as repo, storage as repos
    actor=auth.ActorScope('u',frozenset({1}),registered=True); session=Session([NS(id='rev')])
    wf=json.dumps(_wf_lookup()); files={'SKILL.md':'# Synthetic','workflow.json':wf}
    target=NS(id='repo',name='Synthetic',created_by='u'); version=NS(id='v',repository_skill_id='repo',repository_skill=target,version_no=1,display_version='v1',status='pending',content_hash='synthetic',source_revision_id='rev',scan_flags=None)
    def create_version(session,**kw): ss.validate_file_set(kw['files']); return version
    with patch.object(rt,'get_session_factory',return_value=lambda:session),patch.object(ss,'get_owned_skill',return_value=NS(id='s',owner_user_id='u')),patch.object(repo.skill_inspection,'revision_files_for_copy',return_value=files),patch.object(repos,'create_skill',return_value=target),patch.object(repos,'create_version',side_effect=create_version):
        out=json.loads(rt.make_upload_skill_executor(actor)('upload_skill',json.dumps({'skill_id':'s','revision_id':'rev','display_version':'v1','name':'Synthetic','confirm_share':True}),'call19'))
    assert out['status']=='pending' and session.commits==1
    return {'status':out['status'],'commits':session.commits,'selects':len(session.statements),'user_confirmation_record':False}

@probe('NEW_answer_json_boundary')
def pjson():
    from app.api.user.conversations import SubmitAnswerBody
    q=NS(kind='information',response_schema={'type':'integer'})
    sr._check_answer_value(q,42)
    try: SubmitAnswerBody(answer=42)
    except Exception as e: rejected=type(e).__name__
    else: raise AssertionError('integer accepted by HTTP model')
    try: sr._check_answer_value(q,'42')
    except Exception as e: string_rejected=type(e).__name__
    else: raise AssertionError('string accepted by integer schema')
    return {'typed_answer_valid_in_runner':True,'http_rejects_integer':rejected,'runner_rejects_string':string_rejected}

@probe('NEW_stale_authorization_cache')
def pcache():
    old=dict(auth._ORDER_IDS_CACHE)
    try:
        auth._ORDER_IDS_CACHE['synthetic-u']=frozenset({30})
        fresh=auth.ActorScope('synthetic-u',frozenset({999}),registered=True)
        resource=next(r for r in data_catalog.get_datasource('demo-business').resources if r.name=='order_details')
        filters=asyncio.run(auth.actor_conditions(resource,fresh))
        assert filters[0].value==[30] or filters[0].value==(30,)
        return {'fresh_customer_scope':[999],'enforced_order_ids':filters[0].value,'cache_key':'user ID only, process-local'}
    finally: auth._ORDER_IDS_CACHE.clear();auth._ORDER_IDS_CACHE.update(old)

@probe('NEW_ci_quick_classification')
def pci():
    from tests.conftest import DB_MARKERS
    p=ROOT/'backend/tests/test_checkpointer_roundtrip.py'; src=p.read_text(encoding='utf-8')
    classified=any(x in src for x in DB_MARKERS)
    assert not classified and 'pymysql.connect(' in src
    ci=(ROOT/'scripts/Ci.ps1').read_text(encoding='utf-8')
    assert "-m 'not integration'" in ci and '& $python -m pytest -q\n' in ci
    return {'real_mysql_test_marked_integration':classified,'quick_selector':'not integration','default_excludes_explicit_markers':False}

@probe('NEW_browser_false_green')
def pgreen():
    import tests.test_browser_gate as browser
    import pytest
    import httpx
    with patch.object(browser.httpx,'get',return_value=httpx.Response(500)):
        try:browser._require('http://synthetic.invalid','synthetic service')
        except pytest.skip.Exception as e: skipped=str(e)
        else:raise AssertionError('500 did not skip')
    ci=(ROOT/'scripts/Ci.ps1').read_text(encoding='utf-8')
    branch=ci[ci.index('if ($WithBrowser)'):ci.index('if ($RealModel)')]
    assert "if ($browserCode -eq 0)" in branch and "$passed += 'browser gate (explicit)'" in branch and 'skipped' not in branch.split('} elseif')[0]
    return {'http_500_result':skipped,'pytest_skip_exit_code':0,'CI_maps_exit_0_to':'PASS'}

@probe('NEW_password_reset_not_enforced')
def preset():
    from app.infrastructure import security
    from app.modules.identity import sessions
    from starlette.requests import Request
    from contextlib import contextmanager
    user=NS(id='synthetic-u',status='active',role='user',must_reset_password=True)
    token=NS(id='synthetic-session',revoked_at=None,expires_at=dt.datetime(2099,1,1),purpose='user')
    s=Session([(token,user),dt.datetime(2026,1,1)])
    s.expunge=lambda u:None
    @contextmanager
    def scope(): yield s
    settings=NS(user_cookie_name='test_user',admin_cookie_name='test_admin')
    req=Request({'type':'http','method':'POST','path':'/api/user/conversations','headers':[(b'authorization',b'Bearer synthetic-token')]})
    with patch.object(security,'get_settings',return_value=settings),patch.object(security,'session_scope',scope):
        returned=security.require_user_session(req)
    assert returned is user and returned.must_reset_password is True
    return {'protected_user_guard':'accepted','must_reset_password':returned.must_reset_password,'actual_authenticate_executed':True}

@probe('NEW_disabled_account_continues_segment')
def pdisable():
    from app.modules.models.model_entry import ToolCallAggregated
    actor=auth.ActorScope('synthetic-u',frozenset({1}),registered=True)
    run=NS(id='r-disable',owner_user_id=actor.user,conversation_id='c')
    calls=[]; deleted=[]
    class DeleteSession(Session):
        def delete(self,skill):deleted.append(skill.id)
    def chat(messages):
        calls.append(len(messages))
        if len(calls)==1:
            # Simulate admin disabling this account while this first request is in flight.
            return loop.AgentTurnResult(ok=True,tool_calls=[ToolCallAggregated(id='delete1',name='manage_workflows',arguments=json.dumps({'action':'delete','skill_id':'s'}))])
        return loop.AgentTurnResult(ok=True,content='done')
    with patch.object(ar,'chat_factory',return_value=chat),patch.object(ar,'_cancel_requested',return_value=False),patch.object(ar,'event_exists',return_value=False),patch.object(ar,'emit_event'),patch.object(ar,'get_actor_scope',return_value=None) as refresh,patch.object(st,'get_session_factory',return_value=DeleteSession),patch.object(ss,'_get_skill',return_value=NS(id='s',owner_user_id=actor.user)):
        app=ar._build_app(InMemorySaver(),run=run,actor=actor)
        state=app.invoke(loop.initial_state('Synthetic'),{'configurable':{'thread_id':'disable'}})
    assert len(calls)==2 and deleted==['s'] and refresh.call_count==0
    return {'new_model_rounds_after_disable':len(calls)-1,'post_disable_write_calls':len(deleted),'account_rechecks_between_nodes':refresh.call_count,'stop_reason':state['stop_reason']}

@probe('NEW_user_mutation_origin_guard')
def porigin():
    from app.infrastructure import security
    from app.api.user import conversations as routes
    from app.modules.identity import models as identity
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from contextlib import contextmanager
    user=NS(id='synthetic-u',status='active',role='user',must_reset_password=False)
    token=NS(id='synthetic-session',revoked_at=None,expires_at=dt.datetime(2099,1,1),purpose='user')
    @contextmanager
    def auth_scope():
        s=Session([(token,user),dt.datetime(2026,1,1)]);s.expunge=lambda x:None;yield s
    @contextmanager
    def route_scope():yield Session()
    settings=NS(user_cookie_name='test_user',admin_cookie_name='test_admin',allowed_origins={'https://user.example.test'})
    app=FastAPI();app.include_router(routes.router,prefix='/api/user')
    with patch.object(security,'get_settings',return_value=settings),patch.object(security,'session_scope',auth_scope),patch.object(routes,'session_scope',route_scope),patch.object(routes.service,'create_conversation',return_value=NS(id='created',title='Synthetic')) as business:
        with TestClient(app,base_url='https://user.example.test') as client:
            client.cookies.set('test_user','synthetic-token')
            response=client.post('/api/user/conversations',json={'title':'Synthetic'},headers={'Origin':'https://untrusted.example.test'})
    assert response.status_code==200 and business.call_count==1
    return {'cookie_authenticated':True,'untrusted_same_site_origin':'https://untrusted.example.test','mutation_status':response.status_code,'business_calls':business.call_count}

baseline=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
print(json.dumps({'baseline':baseline,'probes':results,'blocked_attempts':blocked},ensure_ascii=False,indent=2,default=str))
Path(__file__).with_name('probe-results.json').write_text(json.dumps(results,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
raise SystemExit(0 if all(r['ok'] for r in results.values()) and not blocked else 1)
