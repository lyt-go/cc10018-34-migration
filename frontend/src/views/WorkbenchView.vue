<template>
  <section class="page" :data-module="meta.key">
    <header class="page-head">
      <div>
        <h2>{{ meta.name }}</h2>
        <p class="page-desc">{{ meta.desc }}</p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-create" type="button" @click="openCreate">
          登记{{ meta.entity }}
        </button>
        <button class="btn" data-testid="export" type="button" @click="exportRows">
          导出{{ meta.name }}清单
        </button>
      </div>
    </header>

    <div class="stat-row">
      <article v-for="item in stats" :key="item.label" class="stat-card">
        <span class="stat-label">{{ item.label }}</span>
        <strong class="stat-value">{{ item.value }}</strong>
      </article>
    </div>

    <p class="status-legend">
      <span v-for="item in statusSummary" :key="item.status" class="legend-item">
        {{ item.status }}：{{ item.count }}
      </span>
    </p>

    <form class="filter-bar" @submit.prevent="reload">
      <label v-for="field in filterFields" :key="field" class="filter-item">
        <span>{{ field }}</span>
        <input
          v-model="filters[field]"
          :data-testid="`filter-${field}`"
          :placeholder="filterPlaceholder(field)"
        />
      </label>
      <button class="btn" data-testid="query" type="submit">查询</button>
      <button class="btn ghost" data-testid="reset" type="button" @click="resetFilters">重置条件</button>
    </form>

    <table class="data-table">
      <thead>
        <tr>
          <th v-for="column in meta.fields" :key="column">{{ column }}</th>
          <th>当前状态</th>
          <th>可执行动作</th>
        </tr>
      </thead>
      <tbody>
        <tr v-for="row in rows" :key="String(row.id)" :data-testid="`row-${row.id}`" :data-status="String(row.status)">
          <td v-for="column in meta.fields" :key="column">
            <template v-if="column === '引用航次'">{{ referenceSummary(row) }}</template>
            <template v-else>{{ displayValue(row, column) }}</template>
          </td>
          <td>{{ row.status }}</td>
          <td class="row-actions">
            <button
              v-for="action in meta.actions"
              :key="action"
              class="link"
              type="button"
              :data-testid="`action-${row.id}-${action}`"
              @click="startAction(action, row)"
            >
              {{ action }}
            </button>
          </td>
        </tr>
        <tr v-if="!rows.length">
          <td :colspan="meta.fields.length + 2" class="empty-state">
            暂无{{ meta.name }}数据，可先登记{{ meta.entity }}
          </td>
        </tr>
      </tbody>
    </table>

    <p v-if="lastResult" class="result-banner" :class="{ 'result-warn': !lastResult.ok }" data-testid="last-result">
      {{ lastResult.message }}
    </p>
    <p v-if="receiptNote" class="receipt-note" data-testid="receipt-note">{{ receiptNote }}</p>

    <div v-if="showCreate" class="modal-backdrop" data-testid="create-modal">
      <form class="modal" @submit.prevent="submitCreate">
        <h3>登记{{ meta.entity }}</h3>
        <template v-for="field in createFields" :key="field">
          <label class="create-field">
            <span>{{ field }}</span>
            <input
              v-model="createValues[field]"
              :data-testid="`create-${field}`"
              :type="inputType(field)"
              :required="isRequired(field)"
              :placeholder="fieldPlaceholder(field)"
            />
          </label>
        </template>
        <div v-if="meta.createDatePair" class="date-pair">
          <label v-for="field in meta.createDatePair" :key="field" class="create-field">
            <span>{{ field }}</span>
            <input
              v-model="createValues[field]"
              :data-testid="`create-${field}`"
              type="date"
              required
            />
          </label>
        </div>
        <p v-if="createError" class="error-text" data-testid="create-error">{{ createError }}</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="submit-create" type="submit" :disabled="creating">
            {{ creating ? '提交中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="dateModal" class="modal-backdrop" data-testid="date-modal">
      <form class="modal" @submit.prevent="submitDateForm">
        <h3>完成航次：补齐起止日期</h3>
        <p class="page-desc">
          该航次此前的日期无法确认或写法不一，请用两个具体日期继续编报。
        </p>
        <div class="date-pair">
          <label class="create-field">
            <span>起始日期</span>
            <input v-model="dateModal.start" data-testid="complete-起始日期" type="date" required />
          </label>
          <label class="create-field">
            <span>结束日期</span>
            <input v-model="dateModal.end" data-testid="complete-结束日期" type="date" required />
          </label>
        </div>
        <p v-if="dateModal.error" class="error-text" data-testid="date-error">{{ dateModal.error }}</p>
        <div class="page-actions">
          <button class="btn" type="button" @click="dateModal = null">取消</button>
          <button class="btn primary" data-testid="submit-complete" type="submit" :disabled="dateModal.saving">
            {{ dateModal.saving ? '提交中…' : '确认完成' }}
          </button>
        </div>
      </form>
    </div>

    <div v-if="actionModal" class="modal-backdrop" data-testid="action-modal">
      <form class="modal" @submit.prevent="submitActionForm">
        <h3>{{ actionModal.title }}</h3>
        <p class="page-desc">
          报告监测周期：<strong>{{ actionModal.period || '未填写' }}</strong>
          <span v-if="actionModal.periodRange">（{{ actionModal.periodRange }}）</span>
        </p>
        <p v-if="actionModal.error" class="error-text" data-testid="action-error">{{ actionModal.error }}</p>

        <h4>已确认日期的结案</h4>
        <table class="data-table" data-testid="material-confirmed">
          <thead>
            <tr><th>选择</th><th>结案编号</th><th>航次编号</th><th>调查海域</th><th>起始日</th><th>结束日</th></tr>
          </thead>
          <tbody>
            <tr v-for="item in actionModal.candidates" :key="item.id" :data-testid="`material-${item.id}`">
              <td>
                <input
                  v-model="actionModal.selected"
                  type="checkbox"
                  :data-testid="`material-check-${item.id}`"
                  :value="item.id"
                />
              </td>
              <td>{{ item.结案编号 }}</td>
              <td>{{ item.航次编号 }}</td>
              <td>{{ item.调查海域 || '—' }}</td>
              <td>{{ item.起始日期 }}</td>
              <td>{{ item.结束日期 }}</td>
            </tr>
            <tr v-if="!actionModal.candidates.length">
              <td colspan="6" class="empty-state">该监测周期内暂无已确认日期的结案</td>
            </tr>
          </tbody>
        </table>

        <template v-if="actionModal.pending.length">
          <h4>日期待核（需补录后才能编报）</h4>
          <table class="data-table" data-testid="material-pending">
            <thead>
              <tr><th>结案编号</th><th>航次编号</th><th>日期原文</th><th>说明</th></tr>
            </thead>
            <tbody>
              <tr v-for="item in actionModal.pending" :key="item.id">
                <td>{{ item.结案编号 }}</td>
                <td>{{ item.航次编号 }}</td>
                <td>{{ item.日期原文 || '—' }}</td>
                <td>{{ item.reason }}</td>
              </tr>
            </tbody>
          </table>
        </template>

        <div class="page-actions">
          <button class="btn" type="button" @click="closeActionForm">取消</button>
          <button class="btn primary" data-testid="submit-materials" type="submit" :disabled="actionModal.saving">
            {{ actionModal.saving ? '提交中…' : actionModal.submitLabel }}
          </button>
        </div>
      </form>
    </div>

    <footer class="page-foot">
      <span>共 {{ total }} 条{{ meta.name }}记录</span>
      <span v-if="errorMessage" class="error-text">{{ errorMessage }}</span>
    </footer>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from 'vue'

import {
  createEntry,
  downloadEntries,
  listEntries,
  loadMaterialCandidates,
  moduleMeta,
  runAction as applyAction,
} from '@/api/backend-service'
import type { ActionResult, ClosureRef, EntryRow } from '@/data/types'

const props = defineProps<{ moduleKey: string }>()
const meta = moduleMeta(props.moduleKey)
const rows = ref<EntryRow[]>([])
const total = ref(0)
const errorMessage = ref('')
const filters = ref<Record<string, string>>({})
const filterFields = computed(() =>
  meta.filterFields
  ?? meta.fields.filter((field) => field !== '日期原文' && field !== '引用航次').slice(0, 3),
)
const showCreate = ref(false)
const creating = ref(false)
const createValues = ref<Record<string, string>>({})
const createError = ref('')
const lastResult = ref<ActionResult | null>(null)
const receiptNote = ref('')
const actionModal = ref<null | {
  title: string
  action: string
  row: EntryRow
  field: string
  submitLabel: string
  period: string
  periodRange: string
  candidates: ClosureRef[]
  pending: ClosureRef[]
  selected: number[]
  saving: boolean
  error: string
}>(null)
const dateModal = ref<null | {
  row: EntryRow
  start: string
  end: string
  saving: boolean
  error: string
}>(null)

const createFields = computed(() => {
  const configured = meta.createFields ?? meta.fields
  const pair = new Set(meta.createDatePair ?? [])
  return configured.filter((field) => !pair.has(field))
})

const stats = computed(() => [
  { label: meta.metrics[0], value: total.value },
  { label: meta.metrics[1], value: rows.value.filter((row) => row.status === meta.statuses[1]).length },
  {
    label: meta.metrics[2],
    value: rows.value.filter((row) => row.status === meta.statuses[meta.statuses.length - 1]).length,
  },
])
const statusSummary = computed(() =>
  meta.statuses.map((status) => ({
    status,
    count: rows.value.filter((row) => String(row.status) === status).length,
  })),
)

function inputType(field: string): string {
  return field.includes('日期') && !meta.createDatePair ? 'date' : 'text'
}

function isRequired(field: string): boolean {
  if (meta.key === 'research_voyage') return field === '航次编号' || field === '调查海域'
  if (meta.key === 'assessment_report') {
    return field === '报告标题' || field === '监测周期' || field === '评价海域'
  }
  return true
}

function fieldPlaceholder(field: string): string {
  if (field.includes('日期')) return 'YYYY-MM-DD'
  if (field === '监测周期') return '如：2026-06~2026-08'
  return `填写${field}`
}

function filterPlaceholder(field: string): string {
  if (field === '起始日期') return '不早于该日期（YYYY-MM-DD）'
  if (field === '结束日期') return '不晚于该日期（YYYY-MM-DD）'
  if (field === '日期状态') return '已确认 / 待核 / 未填写'
  if (field === '监测周期') return '如：2026-06~2026-08'
  return `按${field}检索`
}

function displayValue(row: EntryRow, column: string): string {
  const value = row[column]
  if (value === null || value === undefined || value === '') {
    return column === '日期状态' && meta.key === 'research_voyage' ? '未填写' : '—'
  }
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

function referenceSummary(row: EntryRow): string {
  const refs = row['引用航次']
  if (!Array.isArray(refs) || !refs.length) return '—'
  return refs
    .map((item) => {
      const ref = item as Record<string, unknown>
      const dates =
        ref['起始日期'] && ref['结束日期']
          ? `${ref['起始日期']}~${ref['结束日期']}`
          : String(ref['日期原文'] || '日期待核')
      const status = ref['日期状态'] ? `（${ref['日期状态']}）` : ''
      return `${ref['航次编号'] ?? '航次'}：${dates}${status}`
    })
    .join('；')
}

function resetFilters() {
  filters.value = {}
  void reload()
}

async function exportRows() {
  errorMessage.value = ''
  try {
    await downloadEntries(meta.key, filters.value)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '导出失败'
  }
}

function openCreate() {
  createValues.value = Object.fromEntries(meta.fields.map((field) => [field, '']))
  createError.value = ''
  errorMessage.value = ''
  showCreate.value = true
}

async function submitCreate() {
  creating.value = true
  createError.value = ''
  errorMessage.value = ''
  try {
    const pair = meta.createDatePair
    if (pair) {
      const [startField, endField] = pair
      const start = createValues.value[startField]
      const end = createValues.value[endField]
      if (start && end && end < start) {
        throw new Error('结束日不得早于起始日')
      }
    }
    const values: Record<string, unknown> = { ...createValues.value }
    const result = await createEntry(meta.key, values as Record<string, string>)
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    lastResult.value = result
    await reload()
  } catch (error) {
    createError.value = error instanceof Error ? error.message : '登记失败'
  } finally {
    creating.value = false
  }
}

async function startAction(action: string, row: EntryRow) {
  errorMessage.value = ''
  const form = meta.actionForms?.[action]
  if (form?.kind === 'report-materials') {
    await openMaterialForm(action, row, form.title, form.submitLabel)
    return
  }

  // 完成航次若日期待核，先用两个日期输入补齐，避免出现两种日期写法并存。
  if (meta.key === 'research_voyage' && action === '完成航次') {
    const start = String(row['起始日期'] ?? '')
    const end = String(row['结束日期'] ?? '')
    const needsDates = String(row['日期状态'] ?? '') !== '已确认' || !start || !end
    if (needsDates) {
      dateModal.value = { row, start, end, saving: false, error: '' }
      return
    }
  }

  await submitAction(action, row, {})
}

async function submitDateForm() {
  const modal = dateModal.value
  if (!modal) return
  modal.saving = true
  modal.error = ''
  try {
    if (!modal.start || !modal.end) throw new Error('请填写起始日期和结束日期')
    if (modal.end < modal.start) throw new Error('结束日不得早于起始日')
    const result = await applyAction(meta.key, Number(modal.row.id), '完成航次', {
      起始日期: modal.start,
      结束日期: modal.end,
    })
    lastResult.value = result
    if (!result.ok) throw new Error(result.message)
    applyReceiptNote('完成航次', result)
    dateModal.value = null
    await reload()
  } catch (error) {
    modal.error = error instanceof Error ? error.message : '完成航次失败'
  } finally {
    if (dateModal.value) dateModal.value.saving = false
  }
}

async function submitAction(action: string, row: EntryRow, values: Record<string, unknown>) {
  try {
    const result = await applyAction(meta.key, Number(row.id), action, values)
    lastResult.value = result
    if (!result.ok) throw new Error(result.message)
    applyReceiptNote(action, result)
    await reload()
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '操作失败'
  }
}

function applyReceiptNote(action: string, result: ActionResult) {
  receiptNote.value = ''
  if (meta.key !== 'research_voyage') return
  const data = (result.data ?? {}) as Record<string, unknown>
  const receipt = data['receipt'] as Record<string, unknown> | null
  if (!receipt) return
  const closure = (data['closure'] ?? {}) as Record<string, unknown>
  const parts = [
    `上一笔${action}${receipt['已受理'] === false ? '未受理' : '已受理'}`,
    `回执 ${receipt['受理回执'] ?? '—'}`,
    `结果：${receipt['结果'] ?? '—'}`,
  ]
  if (action === '完成航次' && data['needs_dates']) {
    parts.push('日期仍待核，请补录起止日期后再编报')
  } else if (closure['结案编号']) {
    parts.push(`结案 ${closure['结案编号']} 可用于报告选材`)
  }
  receiptNote.value = parts.join(' · ')
}

async function openMaterialForm(
  action: string,
  row: EntryRow,
  title: string,
  submitLabel: string,
) {
  try {
    const payload = await loadMaterialCandidates(Number(row.id), String(row['监测周期'] ?? ''))
    actionModal.value = {
      title,
      action,
      row,
      field: '监测周期',
      submitLabel,
      period: payload.period,
      periodRange: payload.period_range,
      candidates: payload.confirmed,
      pending: payload.pending,
      selected: payload.selected ?? [],
      saving: false,
      error: payload.message || '',
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '结案材料读取失败'
  }
}

function closeActionForm() {
  actionModal.value = null
}

async function submitActionForm() {
  const modal = actionModal.value
  if (!modal) return
  modal.saving = true
  modal.error = ''
  try {
    if (!modal.selected.length) throw new Error('请至少选择一份结案材料')
    const result = await applyAction(meta.key, Number(modal.row.id), modal.action, {
      closure_ids: modal.selected,
      [modal.field]: modal.period,
    })
    if (!result.ok) throw new Error(result.message)
    lastResult.value = result
    actionModal.value = null
    await reload()
  } catch (error) {
    modal.error = error instanceof Error ? error.message : '选用失败'
  } finally {
    if (actionModal.value) actionModal.value.saving = false
  }
}

async function reload() {
  errorMessage.value = ''
  try {
    const payload = await listEntries(meta.key, filters.value)
    rows.value = payload.items
    total.value = payload.total
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '业务列表读取失败'
  }
}

onMounted(reload)
</script>
