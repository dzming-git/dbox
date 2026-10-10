<script setup lang="ts">
import { ref, computed, onMounted, nextTick, onActivated, onDeactivated, onUnmounted } from 'vue'
import { renderMarkdown } from '../utils/markdown'
import { useRouter, useRoute } from 'vue-router'
import { useUserStore } from '../stores/userStore'
import { postApi, resourceApi } from '../api'
import { usePullToRefresh } from '../composables/usePullToRefresh'
import type { Post, PostRef, ResourceIndex } from '../types'
import MediaCard from '../components/MediaCard.vue'
import WatchLaterButton from '../components/WatchLaterButton.vue'
import BaseModal from '../components/BaseModal.vue'
import ResourceFilterBar from '../components/ResourceFilterBar.vue'
import { MEDIA_TABS, type MediaTab } from '../constants/mediaTabs'

// 嵌入首页时由 Home 传入当前 tab，并把切换请求抛回去（独立页用不到）
const props = defineProps<{ mediaTab?: MediaTab }>()
const emit = defineEmits<{ (e: 'tab-change', v: string): void }>()

const userStore = useUserStore()
const router = useRouter()

const posts = ref<Post[]>([])
const loading = ref(false)
const error = ref('')

const KIND_LABEL: Record<string, string> = {
  video_file: '视频',
  gallery_folder: '图集',
  text: '文本',
}

// 把帖子引用解析为 MediaCard 需要的 MediaItem（含「只属于帖子」资源的兜底呈现）
const toMediaItem = (refItem: PostRef) => {
  // 优先使用后端给出的引用级封面（兼容“帖子专属、无 Gallery/Video 实体”的情况）
  const cover = (refItem as any).cover_url || ''
  const images = (refItem as any).images || null  // 图集内联图片 URL 列表（已带 ?post=1）
  if (refItem.video) {
    const v = refItem.video
    return { type: 'video', hash: v.hash, title: v.title, cover: cover || v.thumbnail || '', duration: v.duration || 0, date: v.created_at } as any
  }
  if (refItem.gallery) {
    const c = refItem.gallery
    return { type: 'gallery', hash: c.hash, title: c.title, cover: cover || (c as any).cover_url || '', pageCount: c.page_count || 0, date: c.created_at, images } as any
  }
  if (refItem.text) {
    return { type: 'gallery', hash: String(refItem.text.resource_index_id), title: refItem.text.presentation?.title || '文本', cover: cover || refItem.text.presentation?.thumbnail || '', pageCount: 0 } as any
  }
  if (refItem.presentation) {
    const p = refItem.presentation
    const isVideo = refItem.kind === 'video_file'
    return {
      type: isVideo ? 'video' : 'gallery',
      hash: String(refItem.resource_index_id),
      title: p.title || '未命名资源',
      cover: cover || p.thumbnail || '',
      duration: isVideo ? (p.duration || 0) : 0,
      pageCount: isVideo ? 0 : (p.page_count || 0),
      images: isVideo ? null : images,
    } as any
  }
  return null
}

// 缩略图/图片 URL 附加 token（认证）
const withToken = (url: string): string => {
  if (!url) return ''
  const token = userStore.token
  if (!token) return url
  const sep = url.includes('?') ? '&' : '?'
  return `${url}${sep}token=${token}`
}

// 网格用的小图：图集页面原图实测均 ~1.2MB（中位 892KB、最大 13MB），帖子网格里
// 逐张展开会把上下滑动拖成卡顿。这两个路由支持 ?w=（后端按宽降采样并缓存），
// 其余 URL 原样返回。
const GRID_IMG_W = 480
const THUMB_CAPABLE_PREFIXES = ['/resource-file/', '/gallery-cover/']
const withGridW = (url: string): string => {
  if (!url || !THUMB_CAPABLE_PREFIXES.some((p) => url.startsWith(p))) return url
  const sep = url.includes('?') ? '&' : '?'
  return `${url}${sep}w=${GRID_IMG_W}`
}
const gridSrc = (url: string): string => withToken(withGridW(url))

// 灯箱要看原图：把网格用的 w= 去掉（其余参数保留）
const fullSrc = (url: string): string => {
  if (!url) return url
  const [path, query = ''] = url.split('?')
  const kept = query.split('&').filter((p) => p && !p.startsWith('w='))
  return kept.length ? `${path}?${kept.join('&')}` : path
}

// 轻量灯箱：帖子流内联图片点击放大
const lightboxVisible = ref(false)
const lightboxImages = ref<string[]>([])
const lightboxIndex = ref(0)
function openLightbox(images: string[], index: number) {
  if (!images || !images.length) return
  lightboxImages.value = images.map(withToken)
  lightboxIndex.value = index
  lightboxVisible.value = true
}

// 策展状态筛选：草稿是「攒素材中」的中间态，默认只看已发布
const STATUS_TABS = [
  { value: 'published', label: '已发布' },
  { value: 'draft', label: '草稿' },
  { value: 'all', label: '全部' },
]
const statusFilter = ref<'published' | 'draft' | 'all'>('published')

const fetchPosts = async () => {
  loading.value = true
  error.value = ''
  try {
    const res: any = await postApi.list({ status: statusFilter.value })
    posts.value = res.posts || []
  } catch (e: any) {
    error.value = e?.message || '加载帖子失败'
  } finally {
    loading.value = false
  }
}

function switchStatus(v: 'published' | 'draft' | 'all') {
  if (statusFilter.value === v) return
  statusFilter.value = v
  fetchPosts()
}

onMounted(fetchPosts)

// 顶部下拉刷新：仅作为独立路由（/posts）时注册，嵌入首页时不接管手势
const route = useRoute()
// 是否由首页内嵌渲染：只有内嵌时才需要 tabs 条
const isEmbedded = computed(() => route.name === 'Home')
const ptr = usePullToRefresh()
function registerPtr() {
  if (route.name !== 'Posts') return
  ptr.setHandler(fetchPosts)
}
onMounted(registerPtr)
onActivated(registerPtr)
onUnmounted(() => ptr.clearHandler())
onDeactivated(() => ptr.clearHandler())
// 供首页 mixed 标签调用
defineExpose({ reload: fetchPosts })

// ============ 新建 / 编辑 ============
const dialogVisible = ref(false)
const editingId = ref<number | null>(null)
const formStatus = ref<'draft' | 'published'>('draft')
const formTitle = ref('')
const formContent = ref('')          // 正文：纯文本 + 内联资源标记 [文字](res:ID:mode)
const saving = ref(false)
const contentInput = ref<any>(null)  // 正文文本框，用于插入标记时光标定位

// 插入资源弹窗
const resourcePickerVisible = ref(false)
const selectedCandidate = ref<ResourceIndex | null>(null)
const pickerDisplayMode = ref<'embed' | 'link'>('embed')  // 超链接+内嵌预览 / 仅超链接

// 候选资源池（弹窗内选择）
const candidateTab = ref<'video_file' | 'gallery_folder' | 'text'>('video_file')
const candidates = ref<ResourceIndex[]>([])
const candidateSearch = ref('')
const candidatesLoaded = ref(false)

const loadCandidates = async () => {
  try {
    const res: any = await resourceApi.pool({
      kind: candidateTab.value,
      search: candidateSearch.value || undefined,
    })
    candidates.value = res.items || []
  } catch {
    candidates.value = []
  }
  candidatesLoaded.value = true
}

// 内联资源标记解析（与后端 parse_post_content_tokens 对应）
const POST_TOKEN_RE = /\[([^\]]*)\]\(res:(\d+):(link|embed)\)/g

// 正文支持极简 Markdown（标题/粗体/斜体/代码/列表/链接），
// 资源标记 [文字](res:ID:mode) 由 renderSegments 单独处理，不交给 Markdown
const md = (t: string) => renderMarkdown(t)

function parseContentTokens(content: string) {
  const out: { resource_index_id: number; mode: string; label: string }[] = []
  if (!content) return out
  POST_TOKEN_RE.lastIndex = 0
  let m: RegExpExecArray | null
  while ((m = POST_TOKEN_RE.exec(content))) {
    out.push({ label: m[1], resource_index_id: parseInt(m[2], 10), mode: m[3] })
  }
  return out
}

function tokenRefIds(content: string) {
  return new Set(parseContentTokens(content).map(t => t.resource_index_id))
}

// 把正文拆成文本段 / 引用段，供视图渲染
function renderSegments(content: string, refs: any[]) {
  const segs: any[] = []
  if (!content) return segs
  const byId = new Map((refs || []).map(r => [r.resource_index_id, r]))
  let last = 0
  POST_TOKEN_RE.lastIndex = 0
  let m: RegExpExecArray | null
  while ((m = POST_TOKEN_RE.exec(content))) {
    if (m.index > last) segs.push({ type: 'text', text: content.slice(last, m.index) })
    const rid = parseInt(m[2], 10)
    segs.push({ type: 'ref', label: m[1], mode: m[3], resource_index_id: rid, ref: byId.get(rid) || null })
    last = m.index + m[0].length
  }
  if (last < content.length) segs.push({ type: 'text', text: content.slice(last) })
  return segs
}

// 正文未引用的引用（兼容旧帖：引用以列表形式存在，不在正文中）
function orphanRefs(post: any) {
  const ids = tokenRefIds(post.content || '')
  return (post.refs || []).filter((r: any) => !ids.has(r.resource_index_id))
}

// 合并帖子所有媒体为朋友圈式统一图片网格
// 每个媒体贡献 1~N 张图片：图集展开全部图片，视频/大图集只用封面缩略图
interface GridImage {
  src: string          // 图片 URL（已带 ?post=1）
  type: 'image' | 'video' | 'gallery'  // 点击行为区分
  link?: string        // 视频/图集点击跳转链接
}
function flatMediaGrid(d: Post): GridImage[] {
  const images: GridImage[] = []
  const seen = new Set<number>()

  const addRef = (ref: any) => {
    if (!ref || seen.has(ref.resource_index_id)) return
    seen.add(ref.resource_index_id)
    const mi = toMediaItem(ref)
    if (!mi) return

    // 图集且图片数 ≤9：全部展开为独立图片（用降采样小图，灯箱再看原图）
    if ((mi as any).images?.length && (mi as any).images.length <= 9) {
      for (const src of (mi as any).images) {
        images.push({ src: gridSrc(src), type: 'image' })
      }
      return
    }

    // 视频：用封面缩略图作为一张网格图，点击跳转视频页
    if ((mi as any).type === 'video' && (mi as any).cover) {
      const v = ref.video
      if (v) {
        images.push({ src: gridSrc((mi as any).cover), type: 'video', link: `/video/${v.hash}?post=1` })
        return
      }
    }

    // 大图集(>9)：用封面作为一张网格图，点击跳转图集页
    if ((mi as any).type === 'gallery' && (mi as any).cover) {
      const g = ref.gallery
      if (g) {
        images.push({ src: gridSrc((mi as any).cover), type: 'gallery', link: `/gallery/${g.hash}?post=1` })
        return
      }
    }

    // 兜底：有 cover 就展示
    if ((mi as any).cover) {
      images.push({ src: gridSrc((mi as any).cover), type: 'image' })
    }
  }

  // 1. 正文内嵌 embed 引用
  if (d.content && d.refs?.length) {
    const byId = new Map((d.refs || []).map((r: any) => [r.resource_index_id, r]))
    POST_TOKEN_RE.lastIndex = 0
    let m: RegExpExecArray | null
    while ((m = POST_TOKEN_RE.exec(d.content))) {
      if (m[3] === 'embed') addRef(byId.get(parseInt(m[2], 10)))
    }
  }

  // 2. 孤立引用
  for (const ref of orphanRefs(d)) addRef(ref)

  return images
}

// 帖子卡片最多展示 3×3（9 张）图片，超出折叠，点开详情看全部
const MAX_CARD_IMAGES = 9
const _gridCache = new WeakMap<Post, { imgs: GridImage[]; total: number; hasMore: boolean }>()
function postGrid(d: Post) {
  const cached = _gridCache.get(d)
  if (cached) return cached
  const all = flatMediaGrid(d)
  const hasMore = all.length > MAX_CARD_IMAGES
  const r = {
    imgs: hasMore ? all.slice(0, MAX_CARD_IMAGES) : all,
    total: all.length,
    hasMore,
  }
  _gridCache.set(d, r)
  return r
}

function labelForRef(r: any) {
  return r.presentation?.title || r.video?.title || r.gallery?.title || r.text?.title || r.location || ('资源 ' + r.resource_index_id)
}

function openRefLink(r: any) {
  if (!r) return
  if (r.video) { router.push(`/video/${r.video.hash}?post=1`); return }
  if (r.gallery) { router.push(`/gallery/${r.gallery.hash}?post=1`); return }
  // 文本 / 仅属于帖子的资源没有独立播放页，链接仅作展示
}

// 关闭前拦截：正文/标题已填但未保存时二次确认
const beforeClose = () => {
  if (!formTitle.value.trim() && !formContent.value.trim()) return true
  return window.confirm('内容未保存，确定放弃吗？')
}

// 编辑既有帖子：editingId 此前只被置 null，没有任何地方赋成帖子 id，
// 于是 save() 里的更新分支永远走不到——等于「帖子只能建、不能改」。
const openEdit = async (d: any) => {
  editingId.value = d.id
  formTitle.value = d.title || ''
  formContent.value = d.content || ''
  formStatus.value = d.status === 'published' ? 'published' : 'draft'
  candidateTab.value = 'video_file'
  candidates.value = []
  candidateSearch.value = ''
  candidatesLoaded.value = false
  dialogVisible.value = true
  await loadCandidates()
}

const openCreate = async () => {
  editingId.value = null
  formTitle.value = ''
  formContent.value = ''
  formStatus.value = 'draft'   // 新建默认草稿，攒完再发布
  candidateTab.value = 'video_file'
  candidates.value = []
  candidateSearch.value = ''
  candidatesLoaded.value = false
  dialogVisible.value = true
  await loadCandidates()
}

const openPost = (d: Post) => {
  const idx = posts.value.findIndex((p) => p.id === d.id)
  const prevId = idx > 0 ? posts.value[idx - 1].id : ''
  const nextId = idx >= 0 && idx < posts.value.length - 1 ? posts.value[idx + 1].id : ''
  const q: Record<string, string> = {}
  if (prevId) q.prev = String(prevId)
  if (nextId) q.next = String(nextId)
  router.push({ path: `/post/${d.id}`, query: q })
}

const openResourcePicker = () => {
  resourcePickerVisible.value = true
  selectedCandidate.value = null
}

const insertResource = () => {
  if (!selectedCandidate.value) return
  const c = selectedCandidate.value
  const label = (c.presentation && c.presentation.title) || c.location || ('资源 ' + c.id)
  const token = `[${label}](res:${c.id}:${pickerDisplayMode.value})`
  const base = contentInput.value
  const el: HTMLTextAreaElement | undefined =
    (base && base.textarea) ? base.textarea : base
  const cur = formContent.value
  if (el) {
    const start = el.selectionStart ?? cur.length
    const end = el.selectionEnd ?? cur.length
    formContent.value = cur.slice(0, start) + token + cur.slice(end)
    nextTick(() => {
      const pos = start + token.length
      el.focus()
      el.setSelectionRange(pos, pos)
    })
  } else {
    formContent.value = cur + token
  }
  resourcePickerVisible.value = false
  selectedCandidate.value = null
}

const save = async () => {
  if (saving.value) return
  saving.value = true
  try {
    const payload = {
      title: formTitle.value,
      content: formContent.value,   // 引用通过正文内联标记表达，后端解析
      status: formStatus.value,     // 草稿 / 已发布
    }
    if (editingId.value) {
      await postApi.update(editingId.value, payload)
    } else {
      await postApi.create(payload)
    }
    dialogVisible.value = false
    await fetchPosts()
  } catch (e: any) {
    error.value = e?.message || '保存失败'
  } finally {
    saving.value = false
  }
}

const onSearchCandidate = async () => {
  candidatesLoaded.value = false
  await loadCandidates()
}

const formatDate = (s?: string) => {
  if (!s) return ''
  const d = new Date(s)
  return isNaN(d.getTime()) ? s : d.toLocaleString('zh-CN')
}
</script>

<template>
  <div class="posts-container" :class="{ embedded: isEmbedded }">
    <!-- 媒体类型 tabs：只在被首页内嵌时渲染（独立页不需要切换媒体类型）。
         帖子暂无筛选维度，故不给筛选入口（避免点开一个空面板）。 -->
    <ResourceFilterBar
      v-if="isEmbedded"
      :tabs="MEDIA_TABS"
      :tab="props.mediaTab"
      :show-filter="false"
      @tab-change="emit('tab-change', $event)"
    />
    <div class="posts-header">
      <h2 class="section-title">帖子</h2>
      <button class="create-btn" @click="openCreate">
        <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2">
          <path d="M12 5v14M5 12h14" />
        </svg>
        新建帖子
      </button>
    </div>

    <p class="hint">帖子通过「资源索引表」自由引用视频 / 图集 / 文本。一个资源可同时出现在多个帖子，也可「只属于帖子、不进视频/图集列表」（如下载脚本把图文+视频一体入库到帖子模式）。</p>

    <!-- 策展状态切换：草稿只对自己可见，攒完素材再发布 -->
    <div class="status-tabs">
      <button
        v-for="t in STATUS_TABS"
        :key="t.value"
        class="status-tab"
        :class="{ active: statusFilter === t.value }"
        @click="switchStatus(t.value as any)"
      >{{ t.label }}</button>
    </div>

    <div v-if="loading" class="loading-container"><div class="spinner"></div><p>加载中...</p></div>
    <div v-else-if="error" class="error-box">{{ error }}</div>
    <div v-else-if="posts.length === 0" class="empty-state">
      <p v-if="statusFilter === 'draft'">没有草稿。在视频/图集/文本页点「引用到帖子」，攒完再回来整理。</p>
      <p v-else>还没有帖子，点击「新建帖子」开始创作。</p>
    </div>

    <div v-else class="posts-list">
      <div v-for="d in posts" :key="d.id" class="post-card" @click="openPost(d)">
        <div class="post-head">
          <div class="post-head-main">
            <h3 v-if="d.title" class="post-title">{{ d.title }}</h3>
            <span v-if="d.status === 'draft'" class="draft-badge">草稿</span>
            <span class="post-date">{{ formatDate(d.created_at) }}</span>
          </div>
          <div class="post-ops" @click.stop>
            <button class="op-btn" title="编辑这篇帖子" @click="openEdit(d)">编辑</button>
            <WatchLaterButton variant="compact" type="post" :id="String(d.id)" :title="d.title || '帖子'" />
          </div>
        </div>

        <!-- 正文文本（纯文字，不含内嵌媒体） -->
        <div v-if="d.content" class="post-content-text">
          <template v-for="(seg, i) in renderSegments(d.content, d.refs)" :key="i">
            <!-- 文本段走 Markdown；引用段仍是自研标记，单独渲染成链接 -->
            <span v-if="seg.type === 'text'" class="md-body" v-html="md(seg.text)"></span>
            <a v-else class="ref-link" @click="openRefLink(seg.ref)">{{ seg.label }}</a>
          </template>
        </div>

        <!-- 统一媒体流（朋友圈式：所有媒体混排为图片网格，最多 3×3） -->
        <div v-if="postGrid(d).imgs.length" class="post-media">
          <div class="moments-grid" :class="`g-${Math.min(postGrid(d).imgs.length, 9)}`">
            <template v-for="(img, gi) in postGrid(d).imgs" :key="gi">
              <div class="grid-img-wrap">
                <!-- 视频/图集封面：点击跳转详情 -->
                <a v-if="img.link" :href="img.link" class="grid-img-link">
                  <img :src="img.src" class="grid-img" loading="lazy" />
                </a>
                <!-- 普通图片：点击灯箱放大 -->
                <img v-else :src="img.src" class="grid-img" loading="lazy"
                  @click="openLightbox(postGrid(d).imgs.filter(i => i.type === 'image').map(i => fullSrc(i.src)), gi)" />
                <span v-if="img.type === 'video'" class="grid-badge video">▶</span>
                <span v-if="postGrid(d).hasMore && gi === 8" class="grid-more">+{{ postGrid(d).total - MAX_CARD_IMAGES }}</span>
              </div>
            </template>
          </div>
        </div>
        <p v-if="!d.content && (!d.refs || !d.refs.length)" class="no-refs">（暂无内容）</p>
        <div class="post-card-foot">
          <span class="open-hint">查看详情 ›</span>
        </div>
      </div>
    </div>

    <!-- 新建 / 编辑弹窗 -->
    <BaseModal
      v-model:visible="dialogVisible"
      :title="editingId ? '编辑帖子' : '新建帖子'"
      max-width="820px"
      :before-close="beforeClose"
    >
      <label class="field-label">标题</label>
      <input class="text-input" v-model="formTitle" placeholder="给这条帖子起个标题" />

      <label class="field-label">状态</label>
      <div class="status-picker">
        <button
          class="status-pick"
          :class="{ active: formStatus === 'draft' }"
          @click="formStatus = 'draft'"
        >草稿（仅自己可见）</button>
        <button
          class="status-pick"
          :class="{ active: formStatus === 'published' }"
          @click="formStatus = 'published'"
        >已发布（进帖子流）</button>
      </div>

      <label class="field-label">正文</label>
      <div class="content-toolbar">
        <button type="button" class="insert-res-btn" @click="openResourcePicker">插入资源</button>
        <span class="content-tip">在正文中随时「插入资源」：以超链接方式嵌入，可选择仅超链接或超链接+内嵌预览。</span>
      </div>
      <textarea ref="contentInput" class="text-area" v-model="formContent" rows="6"
        placeholder="写点什么... 例如：今天看了 [一个很棒的片子](res:12:embed)，强烈推荐！"></textarea>

      <template #footer>
        <button class="cancel-btn" @click="dialogVisible = false">取消</button>
        <button class="save-btn" :disabled="saving" @click="save">{{ saving ? '保存中...' : '保存' }}</button>
      </template>
    </BaseModal>

    <!-- 插入资源弹窗 -->
    <BaseModal
      v-model:visible="resourcePickerVisible"
      title="插入资源"
      max-width="720px"
    >
      <p class="content-tip">选择一个资源插入到正文光标处，作为超链接；可指定展示方式。</p>

      <div class="picker">
        <div class="picker-tabs">
          <button :class="{ active: candidateTab === 'video_file' }" @click="candidateTab = 'video_file'; candidatesLoaded = false; loadCandidates()">视频</button>
          <button :class="{ active: candidateTab === 'gallery_folder' }" @click="candidateTab = 'gallery_folder'; candidatesLoaded = false; loadCandidates()">图集</button>
          <button :class="{ active: candidateTab === 'text' }" @click="candidateTab = 'text'; candidatesLoaded = false; loadCandidates()">文本</button>
          <input class="picker-search" v-model="candidateSearch" @keyup.enter="onSearchCandidate" placeholder="搜索" />
        </div>
        <div class="picker-grid">
          <div
            v-for="item in candidates"
            :key="item.id"
            class="picker-item"
            :class="{ selected: selectedCandidate && selectedCandidate.id === item.id }"
            @click="selectedCandidate = item"
          >
            <img :src="item.presentation?.thumbnail || ''" class="picker-thumb" />
            <span class="picker-name">{{ item.presentation?.title || item.location }}</span>
          </div>
          <p v-if="candidates.length === 0" class="ref-empty">该模式暂无资源</p>
        </div>
      </div>

      <div class="display-mode">
        <span class="field-label" style="margin:0">展示方式</span>
        <label class="mode-opt"><input type="radio" value="embed" v-model="pickerDisplayMode" /> 超链接 + 内嵌预览</label>
        <label class="mode-opt"><input type="radio" value="link" v-model="pickerDisplayMode" /> 仅超链接</label>
      </div>

      <template #footer>
        <button class="cancel-btn" @click="resourcePickerVisible = false">取消</button>
        <button class="save-btn" :disabled="!selectedCandidate" @click="insertResource">插入</button>
      </template>
    </BaseModal>

    <!-- 内联图片灯箱 -->
    <Teleport to="body">
      <div v-if="lightboxVisible" class="lightbox-overlay" @click="lightboxVisible = false">
        <button class="lightbox-close" @click.stop="lightboxVisible = false">×</button>
        <img v-if="lightboxImages[lightboxIndex]" :src="lightboxImages[lightboxIndex]" class="lightbox-img" @click.stop />
        <div v-if="lightboxImages.length > 1" class="lightbox-nav">
          <button :disabled="lightboxIndex === 0" @click.stop="lightboxIndex = Math.max(0, lightboxIndex - 1)">‹</button>
          <span>{{ lightboxIndex + 1 }} / {{ lightboxImages.length }}</span>
          <button :disabled="lightboxIndex === lightboxImages.length - 1" @click.stop="lightboxIndex = Math.min(lightboxImages.length - 1, lightboxIndex + 1)">›</button>
        </div>
      </div>
    </Teleport>
  </div>
</template>

<style scoped>
.posts-container { padding: 20px; max-width: 1400px; margin: 0 auto; width: 100%; box-sizing: border-box; }
/* 同图集：嵌入首页时不再叠加一层内边距/宽度限制，避免工具条位置随 tab 变化 */
.posts-container.embedded { padding: 0; max-width: none; }

/* 移动端：帖子流此前完全没有断点，卡片内边距与 3 列九宫格在窄屏上很挤 */
@media (max-width: 768px) {
  .posts-container { padding: 12px 10px; }
  .posts-header { flex-wrap: wrap; gap: 10px; }
  .section-title { font-size: 18px; }
  .post-card { padding: 12px; border-radius: 12px; }
  .post-title { font-size: 15px; }
  /* 九宫格在窄屏统一降到 2 列，避免每张图小到看不清 */
  .moments-grid.g-3,
  .moments-grid.g-5,
  .moments-grid.g-6,
  .moments-grid.g-7,
  .moments-grid.g-8,
  .moments-grid.g-9 { grid-template-columns: repeat(2, 1fr); }
  .post-ops { gap: 6px; }
  .status-tabs { overflow-x: auto; }
}
.posts-header { display: flex; align-items: center; justify-content: space-between; }
.section-title { font-size: 20px; font-weight: 600; color: var(--text-primary); margin: 0; }
.create-btn {
  display: inline-flex; align-items: center; gap: 6px;
  padding: 8px 16px; border: none; border-radius: 8px;
  background: var(--accent); color: var(--text-on-accent); font-size: 14px; cursor: pointer;
}
.create-btn:hover { background: var(--accent-active); }
.hint { color: var(--text-secondary); font-size: 13px; margin: 8px 0 16px; line-height: 1.5; }

/* 策展状态切换 */
.status-tabs { display: flex; gap: 6px; margin-bottom: 14px; }
.status-tab {
  background: var(--bg-surface-hover);
  color: var(--text-secondary);
  border: 1px solid var(--bg-surface-2);
  border-radius: 999px;
  padding: 4px 14px;
  font-size: 12px;
  cursor: pointer;
  transition: color 0.18s ease, border-color 0.18s ease, background 0.18s ease;
}
.status-tab:hover { color: var(--text-primary); border-color: var(--border-default); }
.status-tab.active { color: var(--accent); border-color: var(--accent); background: var(--accent-soft); }
.draft-badge {
  font-size: 11px;
  color: var(--warning);
  border: 1px solid var(--warning-soft);
  background: var(--warning-soft);
  border-radius: 999px;
  padding: 1px 8px;
}
.status-picker { display: flex; gap: 8px; margin: 6px 0 12px; }
.status-pick {
  background: var(--bg-surface-hover);
  color: var(--text-secondary);
  border: 1px solid var(--border-default);
  border-radius: 8px;
  padding: 6px 12px;
  font-size: 12px;
  cursor: pointer;
}
.status-pick.active { color: var(--accent); border-color: var(--accent); background: var(--accent-soft); }

.loading-container { display: flex; flex-direction: column; align-items: center; justify-content: center; min-height: 200px; color: var(--text-secondary); }
.spinner { width: 36px; height: 36px; border: 3px solid var(--border-default); border-top-color: var(--accent); border-radius: 50%; animation: spin 1s linear infinite; }
@keyframes spin { to { transform: rotate(360deg); } }
.error-box { color: var(--danger); padding: 12px; background: var(--danger-soft); border-radius: 8px; }
.empty-state { color: var(--text-tertiary); text-align: center; padding: 60px 0; }

.posts-list { display: flex; flex-direction: column; gap: 20px; }
.post-card { background: var(--bg-surface); border: 1px solid var(--border-default); border-radius: 14px; padding: 18px; cursor: pointer; transition: border-color 0.15s, transform 0.15s; }
.post-card:hover { border-color: var(--accent); transform: translateY(-2px); }
.post-head { display: flex; align-items: flex-start; justify-content: space-between; gap: 12px; }
.post-head-main { cursor: pointer; display: flex; align-items: baseline; gap: 10px; flex: 1; min-width: 0; }
.post-card:hover .post-title { color: var(--accent); }
.post-title { font-size: 17px; font-weight: 600; color: var(--text-primary); margin: 0; }
.post-title--empty { color: var(--text-tertiary); font-weight: 500; }
.post-date { font-size: 12px; color: var(--text-tertiary); }
.post-ops { display: flex; gap: 8px; flex-shrink: 0; }
.post-card-foot { display: flex; justify-content: flex-end; margin-top: 12px; }
.open-hint { font-size: 13px; color: var(--accent); opacity: 0; transition: opacity 0.15s; }
.post-card:hover .open-hint { opacity: 1; }
.op-btn { padding: 5px 12px; border: 1px solid var(--border-default); background: var(--bg-surface-hover); color: var(--text-secondary); border-radius: 6px; font-size: 13px; cursor: pointer; }
.op-btn:hover { color: var(--accent); }
.op-btn.danger:hover { color: var(--danger); border-color: var(--danger); }
/* 正文纯文字 */
.post-content-text { color: var(--text-secondary); font-size: 14px; line-height: 1.65; margin: 10px 0 8px; white-space: pre-wrap; word-break: break-word; }
/* Markdown 渲染结果（v-html）：只调整排版，不引入新配色 */
.md-body :deep(h3), .md-body :deep(h4) { color: var(--text-primary); font-size: 15px; margin: 8px 0 4px; }
.md-body :deep(p) { margin: 0 0 6px; white-space: pre-wrap; }
.md-body :deep(ul) { margin: 4px 0 8px; padding-left: 20px; }
.md-body :deep(li) { margin: 2px 0; }
.md-body :deep(code) { background: var(--bg-surface-2); border-radius: 4px; padding: 1px 5px; font-size: 13px; }
.md-body :deep(a) { color: var(--accent); text-decoration: none; }
.md-body :deep(a):hover { text-decoration: underline; }
.ref-link { color: var(--accent); cursor: pointer; text-decoration: none; }
.ref-link:hover { text-decoration: underline; }

/* 统一媒体流（朋友圈式网格） */
.post-media { margin-top: 10px; }

/* 朋友圈图片网格 —— 所有媒体（图片/视频封面/图集封面）统一混排 */
.moments-grid { display: grid; gap: 4px; border-radius: 10px; overflow: hidden; width: 100%; max-width: 480px; }
.grid-img-wrap { position: relative; display: block; cursor: pointer; border-radius: 6px; overflow: hidden; }
.grid-img { display: block; width: 100%; aspect-ratio: 1 / 1; object-fit: cover; background: var(--bg-surface-hover); border-radius: 6px; cursor: pointer; transition: opacity 0.15s; }
.grid-img:hover { opacity: 0.88; }

/* 视频播放角标 */
.grid-badge.video {
  position: absolute; bottom: 8px; right: 8px;
  width: 28px; height: 28px; border-radius: 50%;
  background: rgba(0,0,0,0.55); color: #fff;
  font-size: 13px; display: flex; align-items: center; justify-content: center;
  pointer-events: none;
}

/* 网格布局 —— 仿微信朋友圈（列数固定，图片随列自适应铺满，避免窄屏溢出） */
.moments-grid.g-1 { grid-template-columns: 1fr; }
.moments-grid.g-1 .grid-img { aspect-ratio: 16 / 10; border-radius: 10px; }
.moments-grid.g-2 { grid-template-columns: repeat(2, 1fr); }
.moments-grid.g-3 { grid-template-columns: repeat(3, 1fr); }
.moments-grid.g-4 { grid-template-columns: repeat(2, 1fr); }
.moments-grid.g-5,
.moments-grid.g-6,
.moments-grid.g-7,
.moments-grid.g-8,
.moments-grid.g-9 { grid-template-columns: repeat(3, 1fr); }
/* 超出 9 张的「更多」角标，盖在第 9 张图上 */
.grid-more {
  position: absolute; top: 0; right: 0; bottom: 0; left: 0;
  display: flex; align-items: center; justify-content: center;
  background: rgba(0,0,0,0.5); color: #fff; font-size: 22px; font-weight: 600;
  border-radius: 8px; pointer-events: none;
}
/* 灯箱 */
.lightbox-overlay { position: fixed; inset: 0; background: rgba(0,0,0,0.88); z-index: 1000; display: flex; align-items: center; justify-content: center; cursor: zoom-out; }
.lightbox-img { max-width: 92vw; max-height: 92vh; object-fit: contain; border-radius: 8px; box-shadow: 0 8px 40px rgba(0,0,0,0.5); cursor: default; }
.lightbox-close { position: absolute; top: 18px; right: 22px; width: 40px; height: 40px; border: none; border-radius: 50%; background: rgba(255,255,255,0.12); color: #fff; font-size: 22px; cursor: pointer; }
.lightbox-close:hover { background: rgba(255,255,255,0.25); }
.lightbox-nav { position: absolute; bottom: 22px; left: 50%; transform: translateX(-50%); display: flex; align-items: center; gap: 16px; color: #fff; font-size: 14px; background: rgba(0,0,0,0.4); padding: 8px 16px; border-radius: 20px; }
.lightbox-nav button { width: 34px; height: 34px; border: none; border-radius: 50%; background: rgba(255,255,255,0.15); color: #fff; font-size: 18px; cursor: pointer; }
.lightbox-nav button:disabled { opacity: 0.3; cursor: default; }
.ref-note { font-size: 12px; color: var(--text-secondary); background: var(--info-soft); border-radius: 6px; padding: 4px 8px; align-self: flex-start; }
.no-refs { color: var(--text-tertiary); font-size: 13px; }

/* 弹窗内容 */
.field-label { display: block; color: var(--text-secondary); font-size: 13px; margin: 14px 0 6px; }
.text-input, .text-area { width: 100%; box-sizing: border-box; background: var(--bg-surface); border: 1px solid var(--border-default); border-radius: 8px; color: var(--text-primary); padding: 10px 12px; font-size: 14px; font-family: inherit; }
.text-area { resize: vertical; }
.text-input:focus, .text-area:focus { outline: none; border-color: var(--accent); }

.content-toolbar { display: flex; align-items: center; gap: 12px; margin: 6px 0; flex-wrap: wrap; }
.insert-res-btn {
  display: inline-flex; align-items: center; gap: 6px;
  padding: 7px 14px; border: 1px solid #2196F3; border-radius: 8px;
  background: rgba(33,150,243,0.12); color: var(--accent); font-size: 13px; cursor: pointer; white-space: nowrap;
}
.insert-res-btn:hover { background: rgba(33,150,243,0.24); color: #90caf9; }
.content-tip { color: var(--text-secondary); font-size: 12px; line-height: 1.5; }

/* ref-link 已合并到 post-content-text 区域 */

.ref-empty { color: var(--text-tertiary); font-size: 13px; }

/* 插入资源弹窗 */
.display-mode { display: flex; align-items: center; gap: 18px; margin-top: 16px; flex-wrap: wrap; }
.mode-opt { display: inline-flex; align-items: center; gap: 6px; color: var(--text-secondary); font-size: 13px; cursor: pointer; }
.mode-opt input { accent-color: var(--accent); }

.picker { background: var(--bg-surface); border: 1px solid var(--border-default); border-radius: 8px; padding: 10px; min-height: 220px; display: flex; flex-direction: column; }
.picker-tabs { display: flex; gap: 6px; margin-bottom: 8px; align-items: center; }
.picker-tabs button { padding: 5px 12px; border: 1px solid var(--border-default); background: var(--bg-surface-hover); color: var(--text-secondary); border-radius: 6px; cursor: pointer; font-size: 13px; }
.picker-tabs button.active { background: var(--accent); color: var(--text-on-accent); border-color: var(--accent); }
.picker-search { margin-left: auto; width: 120px; background: var(--bg-surface); border: 1px solid var(--border-default); border-radius: 6px; color: var(--text-secondary); padding: 5px 8px; font-size: 12px; }
.picker-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(80px, 1fr)); gap: 8px; overflow-y: auto; flex: 1; }
.picker-item { position: relative; cursor: pointer; border: 2px solid transparent; border-radius: 8px; overflow: hidden; background: #000; }
.picker-item.selected { border-color: var(--accent); }
.picker-thumb { width: 100%; aspect-ratio: 16/9; object-fit: cover; display: block; background: var(--bg-surface-2); }
.picker-name { display: block; font-size: 11px; color: var(--text-secondary); padding: 2px 4px; overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

.modal-ops { display: flex; justify-content: flex-end; gap: 12px; margin-top: 20px; }
.cancel-btn { padding: 8px 18px; border: 1px solid var(--border-default); background: var(--bg-surface-hover); color: var(--text-secondary); border-radius: 8px; cursor: pointer; }
.cancel-btn:hover { color: var(--accent); }
.save-btn { padding: 8px 22px; border: none; border-radius: 8px; background: var(--accent); color: var(--text-on-accent); font-size: 14px; cursor: pointer; }
.save-btn:disabled { opacity: 0.6; cursor: not-allowed; }
.save-btn:hover:not(:disabled) { background: var(--accent-active); }
</style>