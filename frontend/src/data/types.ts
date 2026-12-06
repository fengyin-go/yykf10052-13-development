/** 工作台的记录、分页结果与操作回执。 */

export type EntryRow = {
  id: number
  status: string
  pending: boolean
  abnormal: boolean
  [field: string]: string | number | boolean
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
  hold?: { action: string; source: string; match_field: string; source_status: string; message: string } | null
  metrics: string[]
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
}

export type BatchMember = {
  member_id: string
  item_no?: string
  name?: string
  status: string
  included_round_ids?: string[]
  current_round_id?: string | null
  item_link_no?: string
  acceptance?: Record<string, unknown> | null
  batch_writeoff?: BatchWriteoffLink | null
  single_writeoff?: BatchWriteoffLink | null
  unhandled_reason?: string
  withdraw_reason?: string
  rejected_receipts?: Record<string, unknown>[]
  [key: string]: unknown
}

export type BatchWriteoffLink = {
  writeoff_no: string
  link_no?: string
  member_id: string
  result_no: string
  receipt_no?: string
  channel?: string
  owner?: string
  round_id?: string | null
  status?: string
  confirmed_at?: string
  intersection?: boolean
  cross_channel_rehandle?: boolean
  [key: string]: unknown
}

export type BatchRound = {
  round_id: string
  title?: string
  member_ids: string[]
  seal_status?: string
  acceptance_no?: string
  accepted_at?: string
  result_callback_status?: string
  masked_result_packets?: Record<string, unknown>[]
  item_links?: Record<string, unknown>[]
  already_writeoff_members?: string[]
  [key: string]: unknown
}

export type BatchEvent = {
  at?: string
  action: string
  message: string
  member_id?: string
  result_no?: string
  [key: string]: unknown
}

export type BatchRow = EntryRow & {
  members?: BatchMember[]
  rounds?: BatchRound[]
  links?: BatchWriteoffLink[]
  events?: BatchEvent[]
  restore_result?: {
    completed_count?: number
    writeoff_detail_count?: number
    reprocessable?: { member_id: string; reason: string; blocked_result_no?: string | null }[]
    blocked?: Record<string, unknown>[]
    restored?: unknown[]
  } | null
  operation_result?: {
    message?: string
    accepted?: number
    rejected?: number
    details?: Record<string, unknown>[]
  } | null
  成员总数?: number
  有效成员数?: number
  撤回数量?: number
  单件核销数?: number
  待办成员数?: number
  核销明细数?: number
}

export type OverviewResult = {
  cards: { label: string; value: number }[]
  modules: { name: string; created: number; pending: number; abnormal: number }[]
}
