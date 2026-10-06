<script setup lang="ts">
import { ref, watch, onMounted, onUnmounted } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { scriptApi } from '../api/script'
import { withExtRuntime } from '../utils/extRuntime'
import { withExtUiKit } from '../utils/extUiKit'
import { LAST_MAIN_ROUTE_KEY } from '../router'
import {
  ensurePanel, setPanelMode, postToPanel, getPanelIframe,
  onPanelMessage, setPanelTitle,
} from '../utils/extPanelHost'

/**
 * 扩展全屏页：与小窗（悬浮面板）是**同一个 iframe 实例**的两种显示形态。
 *
 * 以前本页会新建一个 srcdoc iframe —— 那等于重建文档，面板脚本从零启动，
 * 小窗里看到的浏览位置、正在输入的文字、视频播放进度全部丢失。
 * 现在改为复用框架层 extPanelHost 的常驻面板实例，仅把形态切成 fullscreen
 * （纯 CSS，DOM 与文档都不动），因此：
 *   · 小窗 → 全屏：现场一模一样（滚动/输入/播放进度原样保留）
 *   · 全屏 → 小窗：同样原样保留
 * 本页自身不再持有 iframe，只负责路由语义、标题与形态切换。
 */
const props = defineProps<{ id?: string }>()
const route = useRoute()
const router = useRouter()

const extId = props.id || (route.params.id as string) || ''
const loading = ref(true)
const error = ref('')

let offMsg: (() => void) | null = null

async function load() {
  loading.value = true
  error.value = ''
  console.log('[DBG-EXT] load start path=' + route.path + ' hash=' + (route.hash || ''))
  try {
    // 两个请求互不依赖（getPanel 只要 extId，manifest 只在下方用于 title/sandbox），
    // 原先一前一后串行、白白多等一次往返。并发取回后再各自使用。
    const [exts, panelHtml]: any = await Promise.all([
      scriptApi.listExtensions(),
      scriptApi.getPanel(extId),
    ])
    const ext = (exts?.extensions || []).find((e: any) => e.id === extId)
    // 前置共享运行时 + UI Kit（宿主主题变量与组件类），让插件与主站观感一致
    const html = withExtUiKit(
      withExtRuntime(panelHtml as unknown as string, extId),
      extId
    )
    const title = ext?.ui?.title || extId
    // 已存在实例则只更新（不重建文档）；不存在则创建并立即切到 fullscreen
    const existed = !!getPanelIframe(extId)
    ensurePanel(extId, {
      html,
      sandbox: ext?.ui?.sandbox,
      title,
      standaloneRoute: ext?.ui?.standalone_route,
    })
    if (!existed) setPanelTitle(extId, title)
    setPanelMode(extId, 'fullscreen')
    // 首条 DBOX_ROUTE/DBOX_MODE 在 ensurePanel 设完 srcdoc 后同步发出，但 srcdoc
    // 脚本异步加载、面板 message 监听器尚未就绪，首条常被丢弃；恢复又完全依赖面板
    // 随后回发的 DBOX_REQUEST_TOKEN，存在竞态窗口。这里额外在 iframe load 事件里
    // 补发一次 runtime，确保面板就绪后必然收到，消除「点了用户/推文详情，浏览器
    // 地址栏却不变」的竞态（urlSyncEnabled 卡在 false 导致 DBOX_URL_SYNC 不发）。
    const pf = getPanelIframe(extId)
    if (pf) pf.addEventListener('load', () => pushRuntime(), { once: true })
    pushRuntime()
  } catch (e: any) {
    error.value = '面板加载失败：' + (e?.message || e)
  } finally {
    loading.value = false
  }
}

function readToken(): string {
  return localStorage.getItem('token')
    || localStorage.getItem('access_token')
    || sessionStorage.getItem('token')
    || ''
}

/**
 * 扩展全屏页的「子路径」：/ext/<id>/ 之后的部分。
 * 面板可把内部路由映射成官方风格的多级路径（如 pixiv 的 /users/103284583），
 * 比 ?view=..&id=.. 更贴近官网结构、也更利于分享与刷新直达。
 * 子路径整体交给面板解析——框架不认识任何插件的子路由语义。
 */
function subPathOf(): string {
  const p = route.path || ''
  const prefix = '/ext/' + extId
  if (!p.startsWith(prefix)) return ''
  return p.slice(prefix.length).replace(/^\/+/, '').replace(/\/+$/, '')
}

/**
 * 主站专属的 query 参数：描述的是核心站点自己的视图状态，与「打开哪个插件」无关。
 *
 * mode 是首页的媒体类型 tab（Home.vue 写 ?mode=video|gallery|mixed|text）。它会跟着 URL
 * 到处跑（复制链接、收藏、浏览器历史、从首页视频流点进详情页…），所以详情页与播放页都各自
 * 手工 `delete q.mode` 兜过它。扩展全屏页此前既不清理、又原样转发给面板，于是一旦被带进来
 * 就永远挂在地址栏上（用户反馈「mode=video 怎么到处都是」）。
 * 这里统一剥掉：既不进地址栏，也不下发给面板；插件自己的深链参数（如 f_search）照旧保留。
 */
const HOST_ONLY_QUERY_KEYS = ['mode']
function hostQuery(q: Record<string, any> | undefined): Record<string, string> {
  const src = q || {}
  const out: Record<string, string> = {}
  for (const k of Object.keys(src)) {
    if (HOST_ONLY_QUERY_KEYS.indexOf(k) >= 0) continue
    out[k] = String((src as any)[k])
  }
  return out
}

/** 用「已清洗的 query」拼出完整路径字符串（含 hash）。 */
function locWithQuery(path: string, hash: string): string {
  const q = hostQuery(route.query as any)
  const qs = Object.keys(q).length
    ? '?' + Object.keys(q)
        .map((k) => `${encodeURIComponent(k)}=${encodeURIComponent(q[k])}`)
        .join('&')
    : ''
  return path + qs + (hash || '')
}

/** 向面板补注入 token/模式/路由 query（每次都读最新 token，避免 401） */
function pushRuntime() {
  if (!getPanelIframe(extId)) return
  console.log('[DBG-EXT] pushRuntime hash=' + (route.hash || '') + ' path=' + route.path)
  const fresh = readToken()
  if (fresh) postToPanel(extId, { type: 'DBOX_TOKEN', token: fresh })
  postToPanel(extId, { type: 'DBOX_MODE', fullscreen: true })
  // 面板据此知道自己被「深链」到哪个子页面（如 /ext/x#/search?q=foo、/ext/ehentai/g/1/ab/）：
  // 子路径 + query + hash 合成**一条**消息下发，理由见 pushRoute 的注释。
  const msg: any = { type: 'DBOX_ROUTE', subPath: subPathOf() }
  if (route.hash) msg.hash = route.hash
  const q = hostQuery(route.query as any)
  if (Object.keys(q).length) msg.query = q
  postToPanel(extId, msg)
}

/**
 * 把面板的内部路由同步到宿主 URL 的 hash（如 /ext/x#/search?q=foo）。
 *
 * 面板是常驻 iframe（srcdoc 或 /api/ui-panel），其内部 location 不可分享、
 * 刷新也丢失，因此「面板内的页面」必须由宿主 URL 承载，用户才能复制/收藏/刷新。
 * 这里只改 hash：同一 path 下 Vue Router 不会重建组件，面板实例与状态都不动。
 * replace=true 用于「同一页面的视图切换」（切 tab 等），避免历史栈被刷屏。
 */
function syncHash(hash: string, replace: boolean) {
  const h = hash.startsWith('#') ? hash : '#' + hash
  console.log('[DBG-EXT] syncHash in=' + hash + ' replace=' + replace + ' route.hash=' + route.hash)
  if (route.hash === h) return
  // 面板给的 hash 已由面板自己 encodeURIComponent 过（中文/空格等）。
  // 若交给 router.replace({ hash })，Vue Router 的 encodeHash 会再套一层
  // encodeURI，把 % 变成 %25 → 双重编码；刷新后面板只解一层，拿到的就是
  // 编码串本身，于是「拿编码后的文字再搜一次」，搜索结果随之改变。
  // 传完整路径字符串可绕过该编码：Vue Router 解析字符串时对 # 之后直接
  // slice、不再编码，从而保证 hash 字节级原样落到地址栏。
  const loc = locWithQuery(route.path, h)
  if (replace) router.replace(loc)
  else router.push(loc)
}

function handleMsg(data: any, id: string) {
  if (!data || id !== extId) return
  console.log('[DBG-EXT] msg ' + data.type + (data.hash !== undefined ? ' hash=' + data.hash : '') + (data.path ? ' path=' + data.path : ''))
  if (data.type === 'DBOX_REQUEST_TOKEN') pushRuntime()
  // 面板内跳转：全屏页本身就是「界面」，直接路由跳转即可（面板实例不动）。
  // replace=true 用于「同一视图内的连续变化」（如翻看上一张/下一张图），
  // 否则每一步都会压一条历史，用户按一次后退只退一张图、退不回列表。
  if (data.type === 'DBOX_NAVIGATE' && data.path) {
    if (data.path === '__back__') {
      if (route.fullPath !== '/' + extId) router.push('/' + extId)
    } else if (data.replace) {
      router.replace(data.path)
    } else {
      router.push(data.path)
    }
  }
  // 面板内部路由变化 → 同步到宿主 URL（可被复制/刷新/前进后退）
  if (data.type === 'DBOX_URL_SYNC' && typeof data.hash === 'string') {
    syncHash(data.hash, !!data.replace)
  }
}

// 宿主 URL 变化（用户点浏览器前进/后退、或地址栏直接改 hash）→ 回推给面板，
// 让面板内部路由跟着走。面板比对自身 hash 后会忽略与自己发出的重复事件。
watch(() => route.hash, (h) => {
  if (!getPanelIframe(extId)) return
  console.log('[DBG-EXT] watch hash=' + h)
  // 独立全屏路由 ⇒ 面板必须是 fullscreen 形态，这里补一次保证性。
  // 只靠 load() 里的 setPanelMode 不够：宿主已停在 /ext/x 时不会再执行 load()，
  // iframe 会保持原来的矮尺寸。幂等，重复调用无害。
  setPanelMode(extId, 'fullscreen')
  postToPanel(extId, { type: 'DBOX_ROUTE', hash: h || '' })
})

/**
 * 把当前宿主 URL 的「子路径 + query + hash」作为**一条**消息下发给面板。
 *
 * 为什么必须合成一条：面板看到的消息就是它对 URL 的唯一认知。若拆成两条
 * （先只给子路径、再补一条 query），面板会对第一条做出错误推论——
 * 例如 `/ext/ehentai/?f_search=<关键词>` 的子路径是空、query 才是内容，
 * 单看空子路径只能理解成「回插件首页」，于是刚渲染的搜索结果被清空，
 * 随后那条 query 又因为「上一次请求还在飞」被丢弃。一条消息 = 一次明确的意图。
 */
function pushRoute() {
  if (!getPanelIframe(extId)) return
  const msg: any = { type: 'DBOX_ROUTE', subPath: subPathOf() }
  if (route.hash) msg.hash = route.hash
  if (route.query && Object.keys(route.query).length) msg.query = { ...route.query }
  postToPanel(extId, msg)
}

// 路径式子路由（官方风格）同理：浏览器前进/后退在 /ext/<id>/users/123 之间切换时
// 回推给面板，让面板内部视图跟着走（面板会自行忽略与自己当前位置相同的回推）。
watch(() => route.path, () => {
  if (!getPanelIframe(extId)) return
  console.log('[DBG-EXT] watch path=' + route.path)
  setPanelMode(extId, 'fullscreen')   // 同上：独立页路径下必须是全屏形态
  pushRoute()
})

// query 变化单独兜一层：Vue Router 的 route.path 不含 query，
// 「同一个路径、只换 ?f_search=」不会触发上面的 watcher。
watch(() => JSON.stringify(route.query || {}), () => {
  if (!getPanelIframe(extId)) return
  console.log('[DBG-EXT] watch query=' + JSON.stringify(route.query || {}))
  setPanelMode(extId, 'fullscreen')
  pushRoute()
})

function goBack() {
  // 全屏页左上角 / 收起按钮的落点：回到「最近一次停留的非扩展页」；
  // 本标签页没有这类记录（如直接粘贴 app 链接进来）则回首页。
  //
  // 不能用 router.back() 赌历史：独立全屏页的历史栈里全是本页自身的 hash 变体
  // （/ext/x、/ext/x#/search?q=…），back() 常常只是换了 hash、组件根本不卸载，
  // 于是落在一个面板已切走、只剩返回条的空壳页上。改为显式 push 确定性落点，
  // 路由必然离开 /ext/*，组件卸载、面板形态由 onUnmounted 兜底移交。
  let target = '/'
  try {
    const saved = sessionStorage.getItem(LAST_MAIN_ROUTE_KEY)
    if (saved && !saved.startsWith('/ext/')) target = saved
  } catch { /* 隐私模式等存储异常时按无记录处理 */ }
  if (target === route.fullPath) target = '/' // 极端情况：记录恰好是当前页，避免原地不动
  router.push(target)
}

// 面板标题栏「收起」或「小窗」按钮（extPanelHost 内建）在全屏态触发：
// 离开全屏路由页回到上一页；mode=floating 表示切回小窗，否则收起（隐藏）。
let pendingExitMode: 'hidden' | 'floating' = 'hidden'
function onExitFullscreen(e: Event) {
  const d = (e as CustomEvent).detail || {}
  if (d.extId && d.extId !== extId) return
  pendingExitMode = d.mode === 'floating' ? 'floating' : 'hidden'
  // 立即切换面板形态，而非等 ExtensionStandalone 卸载（onUnmounted）才切：
  // 直接通过 URL 打开时路由可能始终停在 /ext/x、组件不卸载，若等卸载再切，
  // 小窗/收起会“点了没反应”。这里先切（即时生效），goBack 再兜底离开空白的独立全屏页。
  if (getPanelIframe(extId)) setPanelMode(extId, pendingExitMode)
  goBack()
}

onMounted(async () => {
  offMsg = onPanelMessage(handleMsg)
  window.addEventListener('dbox-ext-exit-fullscreen', onExitFullscreen as EventListener)
  // URL 自愈：地址栏里若带着主站专属参数（如 ?mode=video），先把它去掉再加载。
  // 走完整路径字符串形式，避免 Vue Router 对 hash 二次编码（见 syncHash 的注释）。
  try {
    const cleaned = locWithQuery(route.path, route.hash || '')
    if (cleaned !== route.fullPath) router.replace(cleaned)
  } catch { /* 极端路径下拼装失败就按原样加载，不影响功能 */ }
  await load()
})

onUnmounted(() => {
  if (offMsg) { offMsg(); offMsg = null }
  window.removeEventListener('dbox-ext-exit-fullscreen', onExitFullscreen as EventListener)
  // 离开全屏页：按 pendingExitMode 收起或切回小窗（均保留全部状态）
  if (extId && getPanelIframe(extId)) setPanelMode(extId, pendingExitMode)
})
</script>

<template>
  <!--
    面板 iframe 由 extPanelHost 常驻在 body 下并以 CSS 铺满视口（fullscreen 形态），
    因此本页不需要也不能再渲染一个 iframe，否则就是重建文档、丢失状态。
    这里只保留一个轻量的返回条与加载/错误提示。
  -->
  <div class="ext-standalone-page">
    <div class="ext-std-header">
      <button class="ext-std-back" @click="goBack">← 返回</button>
      <span class="ext-std-title">{{ extId }}</span>
    </div>
    <div v-if="loading" class="ext-std-tip">加载中…</div>
    <div v-else-if="error" class="ext-std-tip ext-std-err">{{ error }}</div>
  </div>
</template>

<style scoped>
.ext-standalone-page {
  position: fixed;
  inset: 0;
  z-index: 2900;
  display: flex;
  flex-direction: column;
  background: #f7f8fa;
}
.ext-std-header {
  display: flex;
  align-items: center;
  gap: 12px;
  height: 44px;
  padding: 0 12px;
  background: #fff;
  border-bottom: 1px solid #e3e6eb;
  flex-shrink: 0;
}
.ext-std-back {
  background: none;
  border: 1px solid #d0d4dc;
  color: #555;
  border-radius: 6px;
  font-size: 13px;
  padding: 4px 12px;
  cursor: pointer;
}
.ext-std-back:hover {
  color: #4f8cff;
  border-color: #4f8cff;
}
.ext-std-title {
  font-weight: 600;
  font-size: 15px;
  color: #1f2329;
}
.ext-std-tip {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
  color: #888;
  font-size: 14px;
}
.ext-std-err {
  color: #d33;
}
</style>
