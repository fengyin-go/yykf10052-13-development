<template>
  <section class="batch-panel" data-testid="batch-panel">
    <header class="page-head">
      <div>
        <h2>批量签名 · 多选成员逐件核销</h2>
        <p class="page-desc">
          一次勾选多条待签项并提交签名回包；封批受理、结果核销、单件确认与原逐件联恢复分开留痕，同一结果号只领取一次。
        </p>
      </div>
      <div class="page-actions">
        <button class="btn primary" data-testid="open-batch-create" type="button" @click="openCreate">
          登记批次与成员
        </button>
        <button class="btn" data-testid="batch-reload" type="button" :disabled="loading" @click="reload()">
          {{ loading ? '加载中…' : '刷新清单' }}
        </button>
      </div>
    </header>

    <div v-if="errorMessage" class="alert alert-error" data-testid="batch-error">{{ errorMessage }}</div>
    <div v-if="noticeMessage" class="alert alert-notice" data-testid="batch-notice">{{ noticeMessage }}</div>

    <div class="batch-layout">
      <aside class="batch-list-card">
        <div class="card-title-row">
          <h3>批次清单</h3>
          <span class="muted">{{ batches.length }} 批</span>
        </div>
        <div v-if="loading && !batches.length" class="empty-state">正在读取批次…</div>
        <button
          v-for="row in batches"
          :key="row.id"
          type="button"
          class="batch-card"
          :class="{ active: selectedId === row.id }"
          :data-testid="`select-batch-${row.id}`"
          @click="selectBatch(row)"
        >
          <strong>{{ String(row['批次编号'] ?? `批次 ${row.id}`) }}</strong>
          <span class="batch-count-line">
            待签 {{ displayNumber(row['待签数量']) }} · 完成 {{ displayNumber(row['完成数量']) }}
          </span>
          <span class="muted batch-state-line">{{ row.status }} / {{ String(row['批次状态'] ?? '—') }}</span>
        </button>
        <div v-if="!loading && !batches.length" class="empty-state">
          暂无批次。可登记 B11，并在成员框填入 A、B、C。
        </div>
      </aside>

      <main v-if="selectedBatch" class="batch-detail">
        <div class="stat-row">
          <article class="stat-card">
            <span class="stat-label">登记成员</span>
            <strong class="stat-value">{{ stats.total }}</strong>
          </article>
          <article class="stat-card">
            <span class="stat-label">批次完成（核销明细）</span>
            <strong class="stat-value">{{ stats.batchCompleted }}</strong>
          </article>
          <article class="stat-card">
            <span class="stat-label">单件通道领取</span>
            <strong class="stat-value">{{ stats.singleCompleted }}</strong>
          </article>
          <article class="stat-card">
            <span class="stat-label">已撤回</span>
            <strong class="stat-value">{{ stats.withdrawn }}</strong>
          </article>
          <article class="stat-card">
            <span class="stat-label">原批可再办</span>
            <strong class="stat-value">{{ stats.reprocessable }}</strong>
          </article>
        </div>

        <div v-if="selectedBatch.restore_result" class="restore-banner" data-testid="restore-summary">
          <strong>恢复结论：</strong>
          批次完成 {{ selectedBatch.restore_result.completed_count ?? 0 }} 件；
          可再办：
          <span v-if="restoreItems.length">{{ restoreItems.map((item) => item.member_id).join('、') }}</span>
          <span v-else>无</span>
          <span v-if="selectedBatch.restore_result.blocked?.length">；同号冲突已拦截 {{ selectedBatch.restore_result.blocked.length }} 条</span>
        </div>

        <section class="panel-card">
          <div class="panel-title-row">
            <h3>成员多选与逐件核销台账</h3>
            <span class="selected-count" data-testid="selected-count">已选 {{ selectedKeys.length }} 件</span>
          </div>
          <div class="table-scroll member-table-scroll">
            <table class="data-table member-table">
              <thead>
                <tr>
                  <th class="checkbox-col">
                    <input
                      type="checkbox"
                      aria-label="全选可办理成员"
                      :checked="allSelected"
                      data-testid="select-all-members"
                      @change="toggleAll"
                    />
                  </th>
                  <th>成员</th>
                  <th>状态</th>
                  <th>受理 / 轮次</th>
                  <th>批次逐件核销联</th>
                  <th>单件服务领取</th>
                  <th>未办原因</th>
                </tr>
              </thead>
              <tbody>
                <tr
                  v-for="member in members"
                  :key="member.member_id"
                  :data-testid="`member-row-${member.member_id}`"
                  :data-status="member.status"
                >
                  <td class="checkbox-col">
                    <input
                      type="checkbox"
                      :checked="selectedKeys.includes(member.member_id)"
                      :disabled="member.status === '已撤回'"
                      :data-testid="`member-select-${selectedBatch.id}-${member.member_id}`"
                      @change="onToggleMember(member.member_id, $event)"
                    />
                  </td>
                  <td>
                    <strong>{{ member.member_id }}</strong>
                    <small class="block-muted">{{ member.name ?? member.member_id }}</small>
                    <small class="block-muted">{{ member.item_link_no ?? '' }}</small>
                  </td>
                  <td>
                    <span class="pill" :class="statusClass(member.status)">{{ member.status }}</span>
                  </td>
                  <td class="nowrap-cell">
                    <div v-if="member.acceptance">
                      {{ String(member.acceptance.acceptance_no ?? '受理联') }}
                    </div>
                    <div class="muted">{{ member.current_round_id ?? '未封批' }}</div>
                  </td>
                  <td>
                    <template v-if="member.batch_writeoff">
                      <div class="link-line">{{ member.batch_writeoff.writeoff_no }}</div>
                      <div class="result-line">{{ member.batch_writeoff.result_no }}</div>
                      <div class="muted">{{ member.batch_writeoff.owner }} · {{ member.batch_writeoff.round_id ?? '无轮次' }}</div>
                    </template>
                    <span v-else class="muted">—</span>
                  </td>
                  <td>
                    <template v-if="member.single_writeoff">
                      <div class="link-line">{{ member.single_writeoff.writeoff_no }}</div>
                      <div class="result-line">{{ member.single_writeoff.result_no }}</div>
                      <div class="muted">{{ member.single_writeoff.owner }}</div>
                    </template>
                    <span v-else class="muted">—</span>
                  </td>
                  <td class="reason-cell">{{ member.unhandled_reason || '—' }}</td>
                </tr>
                <tr v-if="!members.length">
                  <td colspan="7" class="empty-state">该批次还没有成员，请先登记 A、B、C 等待签项。</td>
                </tr>
              </tbody>
            </table>
          </div>

          <div class="member-toolbar">
            <label class="toolbar-field">
              <span>新增成员（逗号分隔）</span>
              <input
                v-model="newMemberText"
                placeholder="例如：A,B,C"
                data-testid="add-members-input"
                @keydown.enter.prevent="addMembers"
              />
            </label>
            <button class="btn" data-testid="add-members-btn" type="button" :disabled="Boolean(busyAction)" @click="addMembers">
              登记成员
            </button>
            <label class="toolbar-field grow">
              <span>撤回原因</span>
              <input v-model="withdrawReason" placeholder="例如：B 已撤回，不纳入完成数量" data-testid="withdraw-reason-input" />
            </label>
            <button
              class="btn danger"
              data-testid="withdraw-selected-btn"
              type="button"
              :disabled="Boolean(busyAction) || !selectedKeys.length"
              @click="withdrawSelected"
            >
              撤回选中（{{ selectedKeys.length }}）
            </button>
            <label class="toolbar-field">
              <span>受理联号（可选）</span>
              <input v-model="acceptanceNo" placeholder="SL-B11-A-01" data-testid="acceptance-no-input" />
            </label>
            <button
              class="btn"
              data-testid="accept-selected-btn"
              type="button"
              :disabled="Boolean(busyAction) || !selectedKeys.length"
              @click="acceptSelected"
            >
              登记受理联
            </button>
          </div>
        </section>

        <section class="panel-card workflow-grid">
          <div class="workflow-col">
            <h3>① 多选封批，先取受理回包</h3>
            <label class="form-field">
              <span>本轮编号</span>
              <input v-model="roundId" placeholder="R2" data-testid="round-id-input" />
            </label>
            <label class="check-label">
              <input v-model="maskCallback" type="checkbox" data-testid="mask-callback-checkbox" />
              遮住结果端回包（只确认封批受理，不消费结果）
            </label>
            <button
              class="btn primary workflow-button"
              data-testid="seal-selected-btn"
              type="button"
              :disabled="Boolean(busyAction) || !selectedKeys.length"
              @click="sealSelected"
            >
              {{ busyAction === '封批' ? '封批中…' : `封批选中 ${selectedKeys.length} 件` }}
            </button>
            <p class="hint">封批会生成受理回包和逐件纳入关联；签名结果在下一步核销消费。</p>
          </div>

          <div class="workflow-col">
            <h3>② 多条回包一次提交、逐件核销</h3>
            <div v-if="!selectedKeys.length" class="hint">先在上方勾选需要批量核销的成员。</div>
            <div v-for="key in selectedKeys" :key="`receipt-${key}`" class="receipt-row">
              <strong class="receipt-member">{{ key }}</strong>
              <input
                v-model="receiptForms[key].result_no"
                :placeholder="`${key} 结果号`"
                :data-testid="`receipt-result-${key}`"
              />
              <input
                v-model="receiptForms[key].receipt_no"
                placeholder="回执号（可选）"
                :data-testid="`receipt-no-${key}`"
              />
            </div>
            <button
              class="btn primary workflow-button"
              data-testid="batch-writeoff-submit"
              type="button"
              :disabled="Boolean(busyAction) || !selectedKeys.length"
              @click="submitSelectedWriteoffs"
            >
              {{ busyAction === '提交签名回包' ? '核销中…' : '提交批量签名回包' }}
            </button>
            <p class="hint">完成数始终等于本批已生成的批次核销明细；撤回件会被拒收并记录原因。</p>
          </div>

          <div class="workflow-col">
            <h3>③ 单件服务按真实回执确认 C</h3>
            <label class="form-field">
              <span>成员</span>
              <select v-model="singleForm.member_id" data-testid="single-member-select">
                <option v-for="member in members" :key="member.member_id" :value="member.member_id">
                  {{ member.member_id }}（{{ member.status }}）
                </option>
              </select>
            </label>
            <label class="form-field">
              <span>结果号</span>
              <input v-model="singleForm.result_no" placeholder="RES-B11-C-SAME" data-testid="single-result-no" />
            </label>
            <label class="form-field">
              <span>回执号</span>
              <input v-model="singleForm.receipt_no" placeholder="RC-B11-C-LATE" data-testid="single-receipt-no" />
            </label>
            <label class="check-label">
              <input v-model="singleSameNumber" type="checkbox" data-testid="single-same-number" />
              同号补回执
            </label>
            <button
              class="btn primary workflow-button"
              data-testid="single-confirm-btn"
              type="button"
              :disabled="Boolean(busyAction)"
              @click="confirmSingle"
            >
              {{ busyAction === '单件确认' ? '确认中…' : '单独请求确认' }}
            </button>
          </div>

          <div class="workflow-col">
            <h3>④ 用原逐件联恢复批结果</h3>
            <p class="hint">
              批确认已受理但结果回包未落到结果端时，按实际受理凭据和原核销联重建清单；
              已被另一通道领取的同号不会重复入账，未纳入/无批次结果的成员进入重新办理清单。
            </p>
            <button
              class="btn workflow-button"
              data-testid="restore-btn"
              type="button"
              :disabled="Boolean(busyAction)"
              @click="restoreBatch"
            >
              {{ busyAction === '恢复批结果' ? '恢复中…' : '恢复批结果' }}
            </button>
            <pre v-if="restoreItems.length" class="reprocess-box" data-testid="reprocess-list">{{ restoreItems
              .map((item) => `${item.member_id}：${item.reason}`)
              .join('\n') }}</pre>
          </div>
        </section>

        <section class="panel-card trace-card">
          <div class="trace-tabs">
            <button
              v-for="tab in traceTabs"
              :key="tab.key"
              type="button"
              :class="{ active: activeTrace === tab.key }"
              :data-testid="`trace-tab-${tab.key}`"
              @click="activeTrace = tab.key"
            >
              {{ tab.label }}
            </button>
          </div>

          <div v-if="activeTrace === 'rounds'" class="trace-content">
            <div v-for="round in selectedBatch.rounds ?? []" :key="round.round_id" class="round-card" :data-testid="`round-${round.round_id}`">
              <header>
                <strong>{{ round.round_id }}</strong>
                <span class="pill pill-neutral">{{ round.seal_status }}</span>
                <span class="muted">{{ round.acceptance_no }}</span>
              </header>
              <p>成员：{{ (round.member_ids ?? []).join('、') || '—' }}</p>
              <p>结果端：{{ round.result_callback_status ?? '—' }}</p>
              <p v-if="round.already_writeoff_members?.length" class="muted">
                已核销、仅纳入轮次不重计：{{ round.already_writeoff_members.join('、') }}
              </p>
              <details v-if="round.masked_result_packets?.length">
                <summary>查看遮蔽的结果端回包（{{ round.masked_result_packets.length }}）</summary>
                <pre>{{ JSON.stringify(round.masked_result_packets, null, 2) }}</pre>
              </details>
              <details>
                <summary>逐件受理关联</summary>
                <pre>{{ JSON.stringify(round.item_links ?? [], null, 2) }}</pre>
              </details>
            </div>
            <div v-if="!(selectedBatch.rounds ?? []).length" class="empty-state">尚无封批轮次。</div>
          </div>

          <div v-else-if="activeTrace === 'events'" class="trace-content event-list">
            <div v-for="(event, index) in [...(selectedBatch.events ?? [])].reverse()" :key="`${event.at}-${index}`" class="event-row">
              <time>{{ event.at ?? '' }}</time>
              <strong>{{ event.action }}</strong>
              <span>{{ event.message }}</span>
            </div>
            <div v-if="!(selectedBatch.events ?? []).length" class="empty-state">尚无操作轨迹。</div>
          </div>

          <div v-else class="trace-content">
            <p class="hint">恢复结论与最近一次逐件核销明细如下：</p>
            <pre class="json-trace" data-testid="trace-json">{{
              JSON.stringify(selectedBatch.restore_result ?? selectedBatch.operation_result ?? {}, null, 2)
            }}</pre>
          </div>
        </section>
      </main>

      <aside v-else class="panel-card empty-detail">
        <h3>逐件核销工作台</h3>
        <p>请从左侧选择一个批次；若清单为空，先登记 B11 和 A、B、C 三件成员。</p>
      </aside>
    </div>

    <div v-if="showCreate" class="modal-backdrop" data-testid="batch-create-modal">
      <form class="modal batch-create-modal" @submit.prevent="submitCreate">
        <h3>登记批量签名批次</h3>
        <label class="create-field">
          <span>批次编号</span>
          <input v-model="createForm.batchNo" required data-testid="create-batch-no" />
        </label>
        <label class="create-field">
          <span>待签数量</span>
          <input v-model="createForm.pending" required inputmode="numeric" data-testid="create-pending-count" />
        </label>
        <label class="create-field">
          <span>完成数量（新批次应为 0）</span>
          <input v-model="createForm.completed" required inputmode="numeric" data-testid="create-completed-count" />
        </label>
        <label class="create-field">
          <span>负责人</span>
          <input v-model="createForm.owner" data-testid="create-owner" />
        </label>
        <label class="create-field">
          <span>成员（逗号、中文逗号或空格分隔）</span>
          <input v-model="createForm.members" placeholder="A,B,C" data-testid="create-members" />
        </label>
        <label class="create-field">
          <span>附注</span>
          <input v-model="createForm.note" data-testid="create-note" />
        </label>
        <div class="page-actions">
          <button class="btn" type="button" @click="showCreate = false">取消</button>
          <button class="btn primary" data-testid="create-batch-submit" type="submit" :disabled="creating">
            {{ creating ? '登记中…' : '确认登记' }}
          </button>
        </div>
      </form>
    </div>
  </section>
</template>

<script setup lang="ts">
import { computed, onMounted, reactive, ref, watch } from 'vue'

import { createEntry, listEntries, runAction } from '@/api/backend-service'
import type { BatchRow } from '@/data/types'

type ReceiptForm = { result_no: string; receipt_no: string }
type TraceTabKey = 'ledger' | 'rounds' | 'events'

const batches = ref<BatchRow[]>([])
const selectedId = ref<number | null>(null)
const loading = ref(false)
const creating = ref(false)
const busyAction = ref('')
const errorMessage = ref('')
const noticeMessage = ref('')
const showCreate = ref(false)

const createForm = reactive({
  batchNo: 'B11',
  pending: '3',
  completed: '0',
  owner: '经办人',
  members: 'A,B,C',
  note: 'B11 逐件核销验收',
})

const newMemberText = ref('')
const selectedKeys = ref<string[]>([])
const withdrawReason = ref('')
const acceptanceNo = ref('')
const roundId = ref('R2')
const maskCallback = ref(true)
const singleSameNumber = ref(true)
const receiptForms = reactive<Record<string, ReceiptForm>>({})
const singleForm = reactive({
  member_id: 'C',
  result_no: 'RES-B11-C-SAME',
  receipt_no: 'RC-B11-C-LATE',
})
const activeTrace = ref<TraceTabKey>('ledger')
const traceTabs: { key: TraceTabKey; label: string }[] = [
  { key: 'ledger', label: '恢复/明细' },
  { key: 'rounds', label: '封批轮次' },
  { key: 'events', label: '操作轨迹' },
]

const selectedBatch = computed<BatchRow | null>(
  () => batches.value.find((batch) => batch.id === selectedId.value) ?? null,
)
const members = computed(() => selectedBatch.value?.members ?? [])
const selectableMembers = computed(() => members.value.filter((member) => member.status !== '已撤回'))
const allSelected = computed(
  () => selectableMembers.value.length > 0
    && selectableMembers.value.every((member) => selectedKeys.value.includes(member.member_id)),
)
const restoreItems = computed(() => selectedBatch.value?.restore_result?.reprocessable ?? [])
const stats = computed(() => ({
  total: members.value.length,
  batchCompleted: selectedBatch.value?.完成数量 ?? 0,
  singleCompleted: selectedBatch.value?.单件核销数 ?? 0,
  withdrawn: selectedBatch.value?.撤回数量 ?? members.value.filter((member) => member.status === '已撤回').length,
  reprocessable: restoreItems.value.length,
}))

watch(
  selectedBatch,
  (batch) => {
    if (!batch) return
    for (const member of batch.members ?? []) {
      if (!receiptForms[member.member_id]) {
        receiptForms[member.member_id] = { result_no: '', receipt_no: '' }
      }
    }
    const memberKeys = new Set((batch.members ?? []).map((member) => member.member_id))
    if (!memberKeys.has(singleForm.member_id) && members.value.length > 0) {
      singleForm.member_id = members.value[0].member_id
    }
  },
  { immediate: true },
)

function displayNumber(value: string | number | boolean | undefined): string | number {
  if (typeof value === 'number' || typeof value === 'string') {
    return value === '' ? '—' : value
  }
  return '—'
}

function statusClass(status: string): string {
  if (status === '已核销') return 'pill-success'
  if (status === '已撤回') return 'pill-danger'
  if (status === '单件已核销') return 'pill-warning'
  if (status === '已受理') return 'pill-info'
  return 'pill-neutral'
}

function splitKeys(text: string): string[] {
  return Array.from(
    new Set(
      text
        .split(/[,，;；\s]+/)
        .map((item) => item.trim())
        .filter(Boolean),
    ),
  )
}

async function reload(preferId?: number) {
  loading.value = true
  errorMessage.value = ''
  try {
    const page = await listEntries('batch_sign')
    batches.value = page.items as BatchRow[]
    if (preferId !== undefined) selectedId.value = preferId
    if (selectedId.value !== null && !batches.value.some((batch) => batch.id === selectedId.value)) {
      selectedId.value = null
    }
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '批量签名清单读取失败'
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  void reload()
})

function openCreate() {
  errorMessage.value = ''
  noticeMessage.value = ''
  showCreate.value = true
}

function selectBatch(row: BatchRow) {
  selectedId.value = row.id
  selectedKeys.value = []
  errorMessage.value = ''
  noticeMessage.value = ''
}

async function submitCreate() {
  creating.value = true
  errorMessage.value = ''
  try {
    const memberKeys = splitKeys(createForm.members)
    const result = await createEntry(
      'batch_sign',
      {
        批次编号: createForm.batchNo.trim(),
        待签数量: createForm.pending.trim(),
        完成数量: createForm.completed.trim(),
        负责人: createForm.owner.trim(),
        附注: createForm.note.trim(),
      },
      { members: memberKeys },
    )
    if (!result.ok) throw new Error(result.message)
    showCreate.value = false
    noticeMessage.value = result.message
    await reload(result.entry?.id ?? undefined)
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : '批次登记失败'
  } finally {
    creating.value = false
  }
}

function toggleAll(event: Event) {
  const checked = (event.target as HTMLInputElement).checked
  selectedKeys.value = checked ? selectableMembers.value.map((member) => member.member_id) : []
}

function onToggleMember(key: string, event: Event) {
  const checked = (event.target as HTMLInputElement).checked
  if (checked) {
    if (!selectedKeys.value.includes(key)) selectedKeys.value.push(key)
    if (!receiptForms[key]) receiptForms[key] = { result_no: '', receipt_no: '' }
  } else {
    selectedKeys.value = selectedKeys.value.filter((item) => item !== key)
  }
}

async function dispatch(action: string, data: Record<string, unknown>): Promise<boolean> {
  const batch = selectedBatch.value
  if (!batch) {
    errorMessage.value = '请先选择一个批量签名批次'
    return false
  }
  busyAction.value = action
  errorMessage.value = ''
  noticeMessage.value = ''
  try {
    const result = await runAction('batch_sign', batch.id, action, data)
    noticeMessage.value = result.message
    if (!result.ok) errorMessage.value = result.message
    await reload(batch.id)
    return result.ok
  } catch (error) {
    errorMessage.value = error instanceof Error ? error.message : `${action}失败`
    return false
  } finally {
    busyAction.value = ''
  }
}

async function addMembers() {
  const keys = splitKeys(newMemberText.value)
  if (!keys.length) {
    errorMessage.value = '请输入至少一个成员编号，例如 A,B,C'
    return
  }
  const ok = await dispatch('登记成员', { members: keys })
  if (ok) newMemberText.value = ''
}

async function withdrawSelected() {
  if (!selectedKeys.value.length) {
    errorMessage.value = '请先勾选要撤回的成员'
    return
  }
  await dispatch('撤回成员', {
    member_ids: [...selectedKeys.value],
    reason: withdrawReason.value.trim() || undefined,
  })
  selectedKeys.value = []
  withdrawReason.value = ''
}

async function acceptSelected() {
  if (!selectedKeys.value.length) {
    errorMessage.value = '请先勾选要登记受理联的成员'
    return
  }
  await dispatch('登记受理联', {
    member_ids: [...selectedKeys.value],
    acceptance_no: acceptanceNo.value.trim() || undefined,
  })
}

async function sealSelected() {
  if (!selectedKeys.value.length) {
    errorMessage.value = '请先多选本轮封批成员'
    return
  }
  const data: Record<string, unknown> = {
    member_ids: [...selectedKeys.value],
    mask_result_callback: maskCallback.value,
  }
  if (roundId.value.trim()) data.round_id = roundId.value.trim()
  await dispatch('封批', data)
  selectedKeys.value = []
}

async function submitSelectedWriteoffs() {
  if (!selectedKeys.value.length) {
    errorMessage.value = '请先勾选要核销的成员'
    return
  }
  const receipts = selectedKeys.value
    .map((key) => ({
      member_id: key,
      result_no: receiptForms[key]?.result_no.trim() ?? '',
      receipt_no: receiptForms[key]?.receipt_no.trim() ?? '',
    }))
    .filter((receipt) => receipt.result_no)
  if (!receipts.length) {
    errorMessage.value = '请为至少一个选中成员填写结果号'
    return
  }
  const data: Record<string, unknown> = { receipts }
  if (roundId.value.trim()) data.round_id = roundId.value.trim()
  await dispatch('提交签名回包', data)
}

async function confirmSingle() {
  if (!singleForm.member_id || !singleForm.result_no.trim()) {
    errorMessage.value = '单件确认需要成员和真实结果号'
    return
  }
  await dispatch('单件确认', {
    member_id: singleForm.member_id,
    receipt: {
      member_id: singleForm.member_id,
      result_no: singleForm.result_no.trim(),
      receipt_no: singleForm.receipt_no.trim(),
      same_number: singleSameNumber.value,
    },
  })
}

async function restoreBatch() {
  await dispatch('恢复批结果', { consume_masked_packets: true })
}
</script>

<style scoped>
.batch-panel {
  min-width: 0;
}
.batch-layout {
  display: grid;
  grid-template-columns: minmax(240px, 320px) minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}
.batch-list-card,
.panel-card,
.empty-detail {
  background: #fff;
  border: 1px solid var(--border);
  border-radius: 12px;
  padding: 16px;
}
.batch-list-card {
  position: sticky;
  top: 16px;
}
.card-title-row,
.panel-title-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  margin-bottom: 12px;
}
.card-title-row h3,
.panel-card h3,
.empty-detail h3 {
  margin: 0;
  font-size: 16px;
  color: #173c32;
}
.batch-card {
  width: 100%;
  display: flex;
  flex-direction: column;
  gap: 5px;
  text-align: left;
  border: 1px solid var(--border);
  background: #fbfdfc;
  border-radius: 10px;
  padding: 12px;
  margin-bottom: 10px;
  cursor: pointer;
  font: inherit;
  color: inherit;
}
.batch-card:hover {
  border-color: #708c70;
  background: #f4f8f2;
}
.batch-card.active {
  border-color: #175849;
  box-shadow: 0 0 0 2px rgb(23 88 73 / 14%);
  background: #f1f7ef;
}
.batch-count-line {
  font-size: 13px;
  font-weight: 600;
}
.batch-state-line {
  font-size: 12px;
}
.muted {
  color: var(--muted);
  font-size: 12px;
}
.alert {
  border-radius: 8px;
  padding: 10px 14px;
  margin: 10px 0;
  font-size: 13px;
  line-height: 1.6;
  white-space: pre-wrap;
}
.alert-error {
  background: #fef3f2;
  border: 1px solid #fecdca;
  color: #b42318;
}
.alert-notice {
  background: #ecfdf3;
  border: 1px solid #abefc6;
  color: #067647;
}
.batch-detail {
  display: flex;
  flex-direction: column;
  gap: 14px;
  min-width: 0;
}
.restore-banner {
  background: #fff8eb;
  border: 1px solid #f7d488;
  color: #7a4d05;
  border-radius: 10px;
  padding: 12px 14px;
  font-size: 13px;
  line-height: 1.7;
}
.selected-count {
  font-size: 13px;
  color: #175849;
  font-weight: 700;
}
.member-table-scroll {
  border: 1px solid var(--border);
  border-radius: 10px;
}
.member-table {
  min-width: 980px;
}
.checkbox-col {
  width: 42px;
  text-align: center;
}
.checkbox-col input {
  width: 16px;
  height: 16px;
  accent-color: #175849;
}
.block-muted {
  display: block;
  color: var(--muted);
  font-size: 11px;
  margin-top: 2px;
}
.nowrap-cell {
  white-space: nowrap;
}
.pill {
  display: inline-block;
  border-radius: 999px;
  padding: 3px 9px;
  font-size: 12px;
  font-weight: 700;
  white-space: nowrap;
}
.pill-neutral {
  background: #eef2f0;
  color: #50665e;
}
.pill-info {
  background: #e0edff;
  color: #1849a9;
}
.pill-success {
  background: #dcfae6;
  color: #067647;
}
.pill-warning {
  background: #fef0c7;
  color: #b54708;
}
.pill-danger {
  background: #fee4e2;
  color: #b42318;
}
.link-line {
  font-family: 'IBM Plex Mono', monospace;
  font-size: 12px;
  font-weight: 700;
}
.result-line {
  font-family: 'IBM Plex Mono', monospace;
  font-size: 12px;
  color: #175849;
}
.reason-cell {
  max-width: 260px;
  color: #92400e;
  font-size: 12px;
  line-height: 1.5;
}
.member-toolbar {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  align-items: flex-end;
  margin-top: 14px;
}
.toolbar-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
  color: var(--muted);
}
.toolbar-field.grow {
  flex: 1 1 220px;
}
.toolbar-field input,
.form-field input,
.form-field select,
.receipt-row input {
  border: 1px solid #9eafa4;
  border-radius: 6px;
  padding: 8px 10px;
  font: inherit;
  min-width: 150px;
}
.btn.danger {
  border-color: #fecdca;
  color: #b42318;
  background: #fff5f5;
}
.workflow-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(250px, 1fr));
  gap: 16px;
}
.workflow-col {
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 14px;
  background: #fbfdfc;
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
}
.workflow-col h3 {
  margin: 0 0 2px;
  font-size: 15px;
}
.form-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
  font-size: 12px;
  color: var(--muted);
}
.check-label {
  display: flex;
  gap: 8px;
  align-items: flex-start;
  font-size: 12px;
  line-height: 1.5;
  color: #344e40;
}
.check-label input {
  margin-top: 2px;
  accent-color: #175849;
}
.workflow-button {
  width: 100%;
}
.hint {
  margin: 0;
  color: var(--muted);
  font-size: 12px;
  line-height: 1.6;
}
.receipt-row {
  display: grid;
  grid-template-columns: 34px 1fr 1fr;
  gap: 6px;
  align-items: center;
}
.receipt-member {
  text-align: center;
  background: #e6ede7;
  border-radius: 6px;
  padding: 7px 0;
}
.receipt-row input {
  min-width: 0;
  width: 100%;
}
.reprocess-box,
.json-trace,
.round-card pre {
  background: #1e293b;
  color: #d1fae5;
  border-radius: 8px;
  padding: 10px;
  font-size: 11px;
  line-height: 1.5;
  overflow-x: auto;
  margin: 0;
  white-space: pre-wrap;
  word-break: break-all;
}
.trace-tabs {
  display: flex;
  gap: 8px;
  margin-bottom: 12px;
  flex-wrap: wrap;
}
.trace-tabs button {
  border: 1px solid var(--border);
  background: #fff;
  border-radius: 999px;
  padding: 7px 14px;
  cursor: pointer;
  font: inherit;
  font-size: 13px;
}
.trace-tabs button.active {
  background: #175849;
  border-color: #175849;
  color: #fff;
}
.round-card {
  border: 1px solid var(--border);
  border-radius: 10px;
  padding: 12px;
  margin-bottom: 12px;
  background: #fbfdfc;
}
.round-card header {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
  align-items: center;
  margin-bottom: 6px;
}
.round-card p {
  margin: 4px 0;
  font-size: 13px;
}
.round-card details {
  margin-top: 8px;
}
.event-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}
.event-row {
  display: grid;
  grid-template-columns: 150px 110px 1fr;
  gap: 10px;
  border-bottom: 1px solid #edf2ee;
  padding-bottom: 8px;
  font-size: 12px;
  line-height: 1.6;
}
.event-row time {
  color: var(--muted);
  font-family: 'IBM Plex Mono', monospace;
}
.event-row strong {
  color: #175849;
}
.empty-detail p {
  color: var(--muted);
  font-size: 13px;
  line-height: 1.7;
}
.batch-create-modal {
  width: min(620px, 100%);
}
@media (max-width: 1100px) {
  .batch-layout {
    grid-template-columns: 1fr;
  }
  .batch-list-card {
    position: static;
  }
}
@media (max-width: 720px) {
  .member-toolbar {
    align-items: stretch;
  }
  .toolbar-field,
  .toolbar-field input,
  .btn {
    width: 100%;
  }
  .receipt-row {
    grid-template-columns: 1fr;
  }
  .event-row {
    grid-template-columns: 1fr;
    gap: 2px;
  }
}
</style>
