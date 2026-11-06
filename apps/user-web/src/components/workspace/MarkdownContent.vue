<script setup lang="ts">
/**
 * 对话正文的轻量 Markdown 渲染（P10-05 效果图对照）。
 *
 * 效果图里助手回答是富文本（标题、粗体、表格），原样显示 `**`/`##` 与
 * 阅读密度不符。这里用自带的块级 + 行内解析器渲染成 VNode，**不使用
 * v-html**——模型输出按纯文本插值，天然无注入面；链接只放行 http/https。
 *
 * 支持子集：标题 #/##/###、段落、无序/有序列表、管道表格、围栏代码块、
 * 引用、分隔线；行内 **粗体**、`代码`、*斜体*、[文字](http(s)://…)。
 * 未识别的形态按原文段落显示（不吞内容）。
 */
import { computed } from 'vue'

interface Inline {
  kind: 'text' | 'strong' | 'code' | 'em' | 'link'
  text: string
  href?: string
}

type Block =
  | { kind: 'heading'; level: 1 | 2 | 3; inlines: Inline[] }
  | { kind: 'paragraph'; inlines: Inline[] }
  | { kind: 'list'; ordered: boolean; items: Inline[][] }
  | { kind: 'table'; header: Inline[][]; rows: Inline[][][] }
  | { kind: 'code'; lang: string; text: string }
  | { kind: 'quote'; inlines: Inline[] }
  | { kind: 'hr' }

const props = defineProps<{ source: string }>()

const SAFE_HREF = /^https?:\/\//i

/** 行内解析：粗体/代码/斜体/安全链接；其余按文本。 */
function parseInline(text: string): Inline[] {
  const out: Inline[] = []
  let rest = text
  const pattern = /(\*\*[^*]+\*\*|`[^`]+`|\*[^*]+\*|\[[^\]]+\]\([^)\s]+\))/
  while (rest.length > 0) {
    const m = pattern.exec(rest)
    if (!m || m.index === undefined) {
      out.push({ kind: 'text', text: rest })
      break
    }
    if (m.index > 0) out.push({ kind: 'text', text: rest.slice(0, m.index) })
    const token = m[0]
    if (token.startsWith('**')) {
      out.push({ kind: 'strong', text: token.slice(2, -2) })
    } else if (token.startsWith('`')) {
      out.push({ kind: 'code', text: token.slice(1, -1) })
    } else if (token.startsWith('*')) {
      out.push({ kind: 'em', text: token.slice(1, -1) })
    } else {
      const link = /^\[([^\]]+)\]\(([^)\s]+)\)$/.exec(token)
      if (link && SAFE_HREF.test(link[2])) {
        out.push({ kind: 'link', text: link[1], href: link[2] })
      } else {
        out.push({ kind: 'text', text: token })
      }
    }
    rest = rest.slice(m.index + token.length)
  }
  return out.length > 0 ? out : [{ kind: 'text', text }]
}

/** 表格行切分：|a|b| → ['a','b']（跳过首尾空段）。 */
function splitRow(line: string): string[] {
  const trimmed = line.trim().replace(/^\|/, '').replace(/\|$/, '')
  return trimmed.split('|').map((cell) => cell.trim())
}

const isDividerRow = (line: string): boolean =>
  /^\s*\|?[\s:|-]+\|?\s*$/.test(line) && line.includes('-')

const blocks = computed<Block[]>(() => {
  const lines = (props.source ?? '').replace(/\r\n/g, '\n').split('\n')
  const out: Block[] = []
  let i = 0
  while (i < lines.length) {
    const line = lines[i]
    const trimmed = line.trim()

    if (trimmed === '') { i += 1; continue }

    // 围栏代码块
    if (trimmed.startsWith('```')) {
      const lang = trimmed.slice(3).trim()
      const body: string[] = []
      i += 1
      while (i < lines.length && !lines[i].trim().startsWith('```')) {
        body.push(lines[i])
        i += 1
      }
      i += 1 // 收尾围栏（缺省时读到末尾）
      out.push({ kind: 'code', lang, text: body.join('\n') })
      continue
    }

    // 分隔线
    if (/^(-{3,}|\*{3,}|_{3,})$/.test(trimmed)) {
      out.push({ kind: 'hr' })
      i += 1
      continue
    }

    // 标题
    const heading = /^(#{1,3})\s+(.*)$/.exec(trimmed)
    if (heading) {
      out.push({
        kind: 'heading',
        level: heading[1].length as 1 | 2 | 3,
        inlines: parseInline(heading[2].trim()),
      })
      i += 1
      continue
    }

    // 表格：当前行含 | 且下一行是分隔行
    if (trimmed.includes('|') && i + 1 < lines.length && isDividerRow(lines[i + 1])) {
      const header = splitRow(trimmed).map(parseInline)
      i += 2
      const rows: Inline[][][] = []
      while (i < lines.length && lines[i].includes('|') && lines[i].trim() !== '') {
        rows.push(splitRow(lines[i]).map(parseInline))
        i += 1
      }
      out.push({ kind: 'table', header, rows })
      continue
    }

    // 引用
    if (trimmed.startsWith('>')) {
      const body: string[] = []
      while (i < lines.length && lines[i].trim().startsWith('>')) {
        body.push(lines[i].trim().replace(/^>\s?/, ''))
        i += 1
      }
      out.push({ kind: 'quote', inlines: parseInline(body.join(' ')) })
      continue
    }

    // 列表（无序 -/*/+ 与有序 1.）
    const bullet = /^[-*+]\s+(.*)$/.exec(trimmed)
    const ordered = /^\d+[.)]\s+(.*)$/.exec(trimmed)
    if (bullet || ordered) {
      const isOrdered = ordered !== null
      const items: Inline[][] = []
      while (i < lines.length) {
        const current = lines[i].trim()
        const b = /^[-*+]\s+(.*)$/.exec(current)
        const o = /^\d+[.)]\s+(.*)$/.exec(current)
        const match = isOrdered ? o : b
        if (!match) break
        items.push(parseInline(match[1].trim()))
        i += 1
      }
      out.push({ kind: 'list', ordered: isOrdered, items })
      continue
    }

    // 段落：连续非空行合并
    const para: string[] = [trimmed]
    i += 1
    while (i < lines.length && lines[i].trim() !== ''
      && !/^(#{1,3})\s/.test(lines[i].trim())
      && !lines[i].trim().startsWith('```')
      && !/^[-*+]\s/.test(lines[i].trim())
      && !/^\d+[.)]\s/.test(lines[i].trim())
      && !lines[i].trim().startsWith('>')) {
      para.push(lines[i].trim())
      i += 1
    }
    out.push({ kind: 'paragraph', inlines: parseInline(para.join(' ')) })
  }
  return out
})
</script>

<template>
  <div class="md">
    <template v-for="(block, index) in blocks" :key="index">
      <h3 v-if="block.kind === 'heading' && block.level === 1" class="md__h md__h--1">
        <template v-for="(seg, si) in block.inlines" :key="si">
          <strong v-if="seg.kind === 'strong'">{{ seg.text }}</strong>
          <code v-else-if="seg.kind === 'code'" class="md__code">{{ seg.text }}</code>
          <em v-else-if="seg.kind === 'em'">{{ seg.text }}</em>
          <a v-else-if="seg.kind === 'link'" :href="seg.href" target="_blank" rel="noopener noreferrer">{{ seg.text }}</a>
          <template v-else>{{ seg.text }}</template>
        </template>
      </h3>
      <h4 v-else-if="block.kind === 'heading' && block.level === 2" class="md__h md__h--2">
        <template v-for="(seg, si) in block.inlines" :key="si">
          <strong v-if="seg.kind === 'strong'">{{ seg.text }}</strong>
          <code v-else-if="seg.kind === 'code'" class="md__code">{{ seg.text }}</code>
          <em v-else-if="seg.kind === 'em'">{{ seg.text }}</em>
          <a v-else-if="seg.kind === 'link'" :href="seg.href" target="_blank" rel="noopener noreferrer">{{ seg.text }}</a>
          <template v-else>{{ seg.text }}</template>
        </template>
      </h4>
      <h5 v-else-if="block.kind === 'heading'" class="md__h md__h--3">
        <template v-for="(seg, si) in block.inlines" :key="si">
          <strong v-if="seg.kind === 'strong'">{{ seg.text }}</strong>
          <code v-else-if="seg.kind === 'code'" class="md__code">{{ seg.text }}</code>
          <em v-else-if="seg.kind === 'em'">{{ seg.text }}</em>
          <a v-else-if="seg.kind === 'link'" :href="seg.href" target="_blank" rel="noopener noreferrer">{{ seg.text }}</a>
          <template v-else>{{ seg.text }}</template>
        </template>
      </h5>

      <p v-else-if="block.kind === 'paragraph'" class="md__p">
        <template v-for="(seg, si) in block.inlines" :key="si">
          <strong v-if="seg.kind === 'strong'">{{ seg.text }}</strong>
          <code v-else-if="seg.kind === 'code'" class="md__code">{{ seg.text }}</code>
          <em v-else-if="seg.kind === 'em'">{{ seg.text }}</em>
          <a v-else-if="seg.kind === 'link'" :href="seg.href" target="_blank" rel="noopener noreferrer">{{ seg.text }}</a>
          <template v-else>{{ seg.text }}</template>
        </template>
      </p>

      <component :is="block.ordered ? 'ol' : 'ul'" v-else-if="block.kind === 'list'" class="md__list">
        <li v-for="(item, li) in block.items" :key="li">
          <template v-for="(seg, si) in item" :key="si">
            <strong v-if="seg.kind === 'strong'">{{ seg.text }}</strong>
            <code v-else-if="seg.kind === 'code'" class="md__code">{{ seg.text }}</code>
            <em v-else-if="seg.kind === 'em'">{{ seg.text }}</em>
            <a v-else-if="seg.kind === 'link'" :href="seg.href" target="_blank" rel="noopener noreferrer">{{ seg.text }}</a>
            <template v-else>{{ seg.text }}</template>
          </template>
        </li>
      </component>

      <div v-else-if="block.kind === 'table'" class="md__table-wrap">
        <table class="md__table">
          <thead>
            <tr>
              <th v-for="(cell, ci) in block.header" :key="ci">
                <template v-for="(seg, si) in cell" :key="si">
                  <strong v-if="seg.kind === 'strong'">{{ seg.text }}</strong>
                  <code v-else-if="seg.kind === 'code'" class="md__code">{{ seg.text }}</code>
                  <template v-else>{{ seg.text }}</template>
                </template>
              </th>
            </tr>
          </thead>
          <tbody>
            <tr v-for="(row, ri) in block.rows" :key="ri">
              <td v-for="(cell, ci) in row" :key="ci">
                <template v-for="(seg, si) in cell" :key="si">
                  <strong v-if="seg.kind === 'strong'">{{ seg.text }}</strong>
                  <code v-else-if="seg.kind === 'code'" class="md__code">{{ seg.text }}</code>
                  <template v-else>{{ seg.text }}</template>
                </template>
              </td>
            </tr>
          </tbody>
        </table>
      </div>

      <pre v-else-if="block.kind === 'code'" class="md__pre"><code>{{ block.text }}</code></pre>

      <blockquote v-else-if="block.kind === 'quote'" class="md__quote">
        <template v-for="(seg, si) in block.inlines" :key="si">
          <strong v-if="seg.kind === 'strong'">{{ seg.text }}</strong>
          <code v-else-if="seg.kind === 'code'" class="md__code">{{ seg.text }}</code>
          <template v-else>{{ seg.text }}</template>
        </template>
      </blockquote>

      <hr v-else-if="block.kind === 'hr'" class="md__hr" />
    </template>
  </div>
</template>

<style scoped>
.md {
  font-size: 15px;
  line-height: 1.7;
  color: var(--text);
  word-break: break-word;
}
.md__p {
  margin: 0 0 10px;
}
.md__p:last-child {
  margin-bottom: 0;
}
.md__h {
  margin: 14px 0 8px;
  color: var(--text);
  font-weight: 600;
  line-height: 1.45;
}
.md__h:first-child {
  margin-top: 0;
}
.md__h--1 { font-size: 18px; }
.md__h--2 { font-size: 16.5px; }
.md__h--3 { font-size: 15.5px; }
.md__list {
  margin: 0 0 10px;
  padding-left: 22px;
}
.md__list li {
  margin: 2px 0;
}
.md__code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 0.9em;
  background: var(--hover-bg);
  border-radius: 4px;
  padding: 1px 5px;
}
.md__pre {
  margin: 0 0 10px;
  padding: 10px 12px;
  background: var(--panel-bg);
  border: 1px solid var(--border);
  border-radius: 8px;
  overflow-x: auto;
}
.md__pre code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 13px;
  color: var(--text);
  white-space: pre;
}
.md__table-wrap {
  margin: 0 0 10px;
  overflow-x: auto;
}
.md__table {
  border-collapse: collapse;
  font-size: 14px;
  min-width: 60%;
}
.md__table th,
.md__table td {
  border: 1px solid var(--border);
  padding: 6px 10px;
  text-align: left;
  vertical-align: top;
}
.md__table th {
  background: var(--panel-bg);
  font-weight: 600;
}
.md__quote {
  margin: 0 0 10px;
  padding: 4px 12px;
  border-left: 2px solid var(--border-strong);
  color: var(--text-secondary);
}
.md__hr {
  border: none;
  border-top: 1px solid var(--border);
  margin: 12px 0;
}
.md a {
  color: var(--accent);
  text-decoration: none;
}
.md a:hover {
  text-decoration: underline;
}
</style>
