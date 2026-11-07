import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
os.chdir(ROOT / 'backend')
sys.path.insert(0, str(ROOT / 'backend'))
blocked = []

def audit(event, args):
    if event == 'open' and isinstance(args[0], (str, bytes, os.PathLike)):
        name = Path(os.fsdecode(args[0])).name.lower()
        if name == '.env' or name.startswith('.env.'):
            blocked.append('credential-file-read')
            raise RuntimeError('review forbids reading environment files')
    if event == 'socket.connect':
        # Windows asyncio creates its wakeup socketpair using loopback TCP.
        # Permit only that stdlib frame, not application localhost connections.
        frame = sys._getframe(1)
        while frame is not None:
            if frame.f_code.co_name == 'socketpair' and Path(frame.f_code.co_filename).name == 'socket.py':
                return
            frame = frame.f_back
        blocked.append('socket-connect')
        raise RuntimeError('review forbids network connections')

sys.addaudithook(audit)
import app.infrastructure.config as config
def denied_settings():
    blocked.append('real-settings')
    raise RuntimeError('review forbids loading actual application settings')
config.get_settings = denied_settings
import app.infrastructure.db as db
def denied_db(*args, **kwargs):
    blocked.append('real-db')
    raise RuntimeError('review forbids application database connections')
db.get_engine = denied_db
db.get_session_factory = denied_db

import pytest
targets = [
    'tests/test_agent_loop.py', 'tests/test_connection_test.py',
    'tests/test_data_catalog.py', 'tests/test_model_entry.py',
    'tests/test_query_database.py', 'tests/usage_billing/test_usage_billing.py',
    'tests/workflow_validation/test_validation.py',
]
result = pytest.main(['-q', '-p', 'no:cacheprovider', *targets])
print('REVIEW_BLOCKED_ATTEMPTS:', blocked)
raise SystemExit(result)
