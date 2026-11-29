/** 纯前端数据层的公共类型：与全栈版后端返回的结构保持一致，换回后端时页面不用改。 */

export type ClosureRef = {
  id: number
  结案编号: string
  航次编号: string
  航次身份?: string
  航次记录id?: number
  调查海域?: string
  起始日期?: string
  结束日期?: string
  日期状态?: string
  日期原文?: string
  报告周期?: string
  受理回执?: string
  selected?: boolean
  selectable?: boolean
  reason?: string
}

export type ReportVoyageReference = {
  closure_id?: number
  结案编号?: string
  航次身份?: string
  航次编号?: string
  航次记录id?: number
  调查海域?: string
  起始日期?: string
  结束日期?: string
  日期状态?: string
  日期原文?: string
  报告周期?: string
}

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  引用航次?: ReportVoyageReference[]
  [field: string]: unknown
}

export type ActionFormMeta = {
  title: string
  kind: 'report-materials'
  field: string
  submitLabel: string
}

export type ModuleMeta = {
  key: string
  name: string
  entity: string
  desc: string
  fields: string[]
  statuses: string[]
  actions: string[]
  actionTargets: Record<string, string>
  metrics: string[]
  /** 新录入表单使用独立的两个日期输入，而不是一个文本框。 */
  createDatePair?: [string, string]
  /** 新录入表单实际展示的字段；不填时沿用 fields。 */
  createFields?: string[]
  /** 筛选栏字段；不填时取 fields 前三个。 */
  filterFields?: string[]
  /** 动作需要额外参数时的表单配置。 */
  actionForms?: Record<string, ActionFormMeta>
}

export type PageResult = {
  items: EntryRow[]
  total: number
  page: number
  size: number
}

export type ActionResult = {
  ok: boolean
  message: string
  entry?: EntryRow | null
  data?: Record<string, unknown> | null
}

export type MaterialCandidates = {
  period: string
  period_range: string
  confirmed: ClosureRef[]
  pending: ClosureRef[]
  selected: number[]
  message: string
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
