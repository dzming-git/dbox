<script setup lang="ts">
import { ref, watch, computed } from 'vue'
import { videoApi, galleryApi, thumbnailApi } from '../api'
import { useVideoStore } from '../stores/videoStore'
import { useGalleryStore } from '../stores/galleryStore'

const props = defineProps<{
  visible: boolean
  type: 'video' | 'gallery'
  item: any
}>()
const emit = defineEmits<{
  'update:visible': [boolean]
  saved: [any]
}>()

const videoStore = useVideoStore()
const galleryStore = useGalleryStore()

const libraries = computed(() => (props.type === 'video' ? videoStore.libraries : galleryStore.libraries))
const isVideo = computed(() => props.type === 'video')

const form = ref({
  title: '',
  description: '',
  library_id: '' as string,
  tags: [] as string[],
  follow_filename: false
})
const saving = ref(false)
const errorMsg = ref('')
const tagInput = ref('')

watch(
  () => [props.visible, props.item],
  () => {
    if (props.visible && props.item) {
      const it = props.item
      form.value = {
        title: it.title || '',
        description: it.description || '',
        library_id: it.library_id != null ? String(it.library_id) : '',
        tags: (it.tags || [])
          .map((t: any) => (t.path ? t.path : t.name ? '/' + t.name : ''))
          .filter(Boolean),
        follow_filename: props.type === 'video' ? !it.title_customized : false
      }
      tagInput.value = ''
      errorMsg.value = ''
    }
  },
  { immediate: true }
)

// ============ 封面选帧 ============
const frameTime = ref<number | null>(null)
const coverBusy = ref(false)
const coverMsg = ref('')

const coverMax = computed(() => {
  const d = Number(props.item?.duration) || 0
  return d > 0 ? Math.floor(d * 10) / 10 : 30
})

// 拖动时只更新数值；真正抽帧由 <img> 发请求（浏览器自带缓存 + 后端按秒落盘）
const frameUrl = computed(() => {
  if (frameTime.value == null) return ''
  return `/api/thumbnail/frame?hash=${props.item?.hash}&t=${frameTime.value}`
})

function onFrameInput(e: Event) {
  const v = Number((e.target as HTMLInputElement).value)
  frameTime.value = isFinite(v) ? Math.round(v * 10) / 10 : 0
}

function fmtTime(sec: number) {
  const s = Math.floor(sec)
  const m = Math.floor(s / 60)
  return `${m}:${String(s % 60).padStart(2, '0')}`
}

async function applyCover() {
  if (frameTime.value == null || coverBusy.value) return
  coverBusy.value = true
  coverMsg.value = ''
  try {
    const res: any = await thumbnailApi.setCover(props.item.hash, frameTime.value)
    if (res?.success) {
      coverMsg.value = '已设为封面'
      // 让列表/详情立即换图（同 hash 会被缓存，加时间戳破缓存）
      const stamp = Date.now()
      if (props.item) {
        props.item.thumbnail = `${res.url}&_=${stamp}`
        props.item.cover_url = props.item.thumbnail
      }
    } else {
      coverMsg.value = res?.message || '设置失败'
    }
  } catch (e: any) {
    coverMsg.value = e?.response?.data?.message || e?.message || '设置失败'
  } finally {
    coverBusy.value = false
  }
}

const normalizeTag = (s: string): string => {
  s = s.trim()
  if (!s) return ''
  return s.startsWith('/') ? s : '/' + s
}

const addTag = () => {
  const t = normalizeTag(tagInput.value)
  if (t && !form.value.tags.includes(t)) form.value.tags.push(t)
  tagInput.value = ''
}
const removeTag = (t: string) => {
  form.value.tags = form.value.tags.filter((x) => x !== t)
}

const close = () => emit('update:visible', false)

const titleFromFilename = (fn: string) => {
  const dot = fn.lastIndexOf('.')
  return dot > 0 ? fn.slice(0, dot) : fn
}

const save = async () => {
  if (!props.item) return
  saving.value = true
  errorMsg.value = ''
  try {
    const libId = form.value.library_id === '' ? null : Number(form.value.library_id)
    // 未选中资源库时不提交该字段：library_id 置空会让资源不属于任何激活库，从列表中消失
    const libField = libId === null ? {} : { library_id: libId }
    const hash = props.item.hash
    const savedTitle = isVideo.value && form.value.follow_filename
      ? '' : form.value.title.trim()
    let savedTags: any[] = []
    if (isVideo.value) {
      await videoApi.updateVideo(hash, {
        title: savedTitle,
        description: form.value.description,
        ...libField
      })
      const tagRes: any = await videoApi.setVideoTags(hash, form.value.tags)
      savedTags = tagRes?.tags || form.value.tags.map((p: string) => ({ name: p.split('/').pop(), path: p }))
    } else {
      await galleryApi.updateGallery(hash, {
        title: savedTitle,
        ...libField
      })
      const tagRes: any = await galleryApi.setGalleryTags(hash, form.value.tags)
      savedTags = tagRes?.tags || form.value.tags.map((p: string) => ({ name: p.split('/').pop(), path: p }))
    }
    const updated = {
      ...props.item,
      title: isVideo.value && form.value.follow_filename
        ? titleFromFilename(props.item.file_name || '') : savedTitle,
      title_customized: isVideo.value ? !form.value.follow_filename : props.item.title_customized,
      description: form.value.description,
      library_id: libId,
      tags: savedTags
    }
    emit('saved', updated)
    close()
  } catch (e: any) {
    errorMsg.value = e?.response?.data?.message || e?.message || '保存失败'
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <Teleport to="body">
    <div v-if="visible" class="drawer-mask" @click="close">
      <div class="edit-drawer" @click.stop>
        <div class="drawer-header">
          <h3>编辑{{ isVideo ? '视频' : '图集' }}</h3>
          <button class="drawer-close" @click="close" title="关闭">×</button>
        </div>

        <div class="drawer-body">
          <label class="field">
            <span class="field-label">标题</span>
            <div class="title-input-row">
              <input
                v-model="form.title"
                class="field-input"
                type="text"
                placeholder="标题"
                :disabled="isVideo && form.follow_filename"
              />
              <label v-if="isVideo" class="follow-filename-toggle" title="标题自动跟随磁盘当前文件名">
                <input v-model="form.follow_filename" type="checkbox" />
                <span>跟随文件名</span>
              </label>
            </div>
          </label>

          <label v-if="isVideo" class="field">
            <span class="field-label">简介</span>
            <textarea v-model="form.description" class="field-textarea" rows="3" placeholder="简介"></textarea>
          </label>

          <!-- 封面选帧：默认封面常是片头黑帧或水印，能自己挑一帧很有用 -->
          <div v-if="isVideo && props.item?.hash" class="field">
            <span class="field-label">封面（拖动滑杆挑一帧）</span>
            <div class="cover-picker">
              <img
                v-if="frameTime != null"
                class="cover-preview"
                :src="frameUrl"
                alt="封面预览"
              />
              <div v-else class="cover-preview placeholder">拖动下方滑杆开始选帧</div>
              <input
                class="cover-range"
                type="range"
                :min="0"
                :max="String(coverMax)"
                step="0.1"
                :value="String(frameTime ?? 0)"
                @input="onFrameInput"
              />
              <div class="cover-actions">
                <span class="cover-time">{{ fmtTime(frameTime ?? 0) }}</span>
                <button type="button" class="pick-btn" :disabled="coverBusy" @click="applyCover">
                  {{ coverBusy ? '设置中…' : '用这一帧做封面' }}
                </button>
              </div>
              <span v-if="coverMsg" class="cover-msg">{{ coverMsg }}</span>
            </div>
          </div>

          <label class="field">
            <span class="field-label">所属资源库</span>
            <select v-model="form.library_id" class="field-input">
              <option value="">未分类 / 全局</option>
              <option v-for="lib in libraries" :key="lib.id" :value="String(lib.id)">
                {{ lib.name }}
              </option>
            </select>
          </label>

          <div class="field">
            <span class="field-label">标签（层级用 / 分隔，回车添加）</span>
            <div class="tag-edit-list">
              <span v-for="t in form.tags" :key="t" class="tag-edit-chip">
                {{ t }}
                <button class="tag-edit-remove" @click="removeTag(t)">×</button>
              </span>
              <input
                v-model="tagInput"
                class="tag-edit-input"
                type="text"
                placeholder="如 /分类/子分类"
                @keyup.enter="addTag"
              />
            </div>
          </div>

          <p v-if="errorMsg" class="drawer-error">{{ errorMsg }}</p>
        </div>

        <div class="drawer-footer">
          <button class="drawer-btn cancel" @click="close">取消</button>
          <button class="drawer-btn save" :disabled="saving" @click="save">
            {{ saving ? '保存中...' : '保存' }}
          </button>
        </div>
      </div>
    </div>
  </Teleport>
</template>

<style scoped>
.drawer-mask {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.55);
  z-index: 1000;
  display: flex;
  justify-content: flex-end;
}
.edit-drawer {
  width: 420px;
  max-width: 92vw;
  height: 100%;
  background: var(--bg-surface);
  border-left: 1px solid var(--border-default);
  display: flex;
  flex-direction: column;
  box-shadow: -8px 0 32px rgba(0, 0, 0, 0.15);
}
.drawer-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 16px 20px;
  border-bottom: 1px solid var(--border-default);
}
.drawer-header h3 {
  margin: 0;
  color: var(--text-primary);
  font-size: 16px;
}
.drawer-close {
  background: transparent;
  border: none;
  color: var(--text-secondary);
  font-size: 24px;
  line-height: 1;
  cursor: pointer;
}
.drawer-close:hover {
  color: var(--text-primary);
}
.drawer-body {
  flex: 1;
  overflow-y: auto;
  padding: 20px;
  display: flex;
  flex-direction: column;
  gap: 16px;
}
.field {
  display: flex;
  flex-direction: column;
  gap: 6px;
}
.field-label {
  color: var(--text-secondary);
  font-size: 13px;
}
/* 封面选帧 */
.cover-picker { display: flex; flex-direction: column; gap: 8px; }
.cover-preview {
  width: 100%;
  max-height: 180px;
  object-fit: contain;
  background: var(--bg-base);
  border: 1px solid var(--border-default);
  border-radius: 8px;
}
.cover-preview.placeholder {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 120px;
  color: var(--text-tertiary);
  font-size: 13px;
}
.cover-range { width: 100%; accent-color: var(--accent); }
.cover-actions { display: flex; align-items: center; justify-content: space-between; gap: 10px; }
.cover-time { font-size: 12px; color: var(--text-tertiary); }
.pick-btn {
  background: var(--accent);
  color: var(--text-on-accent);
  border: none;
  border-radius: 8px;
  padding: 6px 14px;
  font-size: 13px;
  cursor: pointer;
}
.pick-btn:disabled { opacity: 0.6; cursor: progress; }
.cover-msg { font-size: 12px; color: var(--text-tertiary); }
.field-input {
  height: 40px;
  padding: 0 12px;
  border: 1px solid var(--border-default);
  border-radius: 8px;
  background: var(--bg-base);
  color: var(--text-primary);
  font-size: 14px;
}

.title-input-row {
  display: flex;
  gap: 8px;
  align-items: center;
}

.follow-filename-toggle {
  flex-shrink: 0;
  display: inline-flex;
  align-items: center;
  gap: 6px;
  height: 40px;
  padding: 0 10px;
  border: 1px solid var(--accent-border);
  border-radius: 8px;
  background: var(--accent-soft);
  color: var(--accent);
  font-size: 13px;
  white-space: nowrap;
  cursor: pointer;
}

.follow-filename-toggle input {
  accent-color: var(--accent);
  margin: 0;
}
.field-textarea {
  padding: 10px 12px;
  border: 1px solid var(--border-default);
  border-radius: 8px;
  background: var(--bg-base);
  color: var(--text-primary);
  font-size: 14px;
  resize: vertical;
  font-family: inherit;
}
.field-input:focus,
.field-textarea:focus {
  outline: none;
  border-color: var(--accent);
}
.tag-edit-list {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  padding: 8px;
  border: 1px solid var(--border-default);
  border-radius: 8px;
  background: var(--bg-base);
}
.tag-edit-chip {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 5px 10px;
  background: var(--accent-soft);
  border: 1px solid var(--accent-border);
  border-radius: 8px;
  color: var(--accent);
  font-size: 13px;
}
.tag-edit-remove {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 16px;
  height: 16px;
  margin-left: 2px;
  border: none;
  border-radius: 50%;
  background: transparent;
  color: var(--text-secondary);
  cursor: pointer;
  font-size: 14px;
  line-height: 1;
  transition: all 0.15s;
}
.tag-edit-remove:hover {
  background: var(--danger);
  color: var(--text-on-accent);
}
.tag-edit-input {
  flex: 1;
  min-width: 140px;
  border: none;
  background: transparent;
  color: var(--text-primary);
  font-size: 13px;
  outline: none;
}
.drawer-error {
  color: var(--danger);
  font-size: 13px;
  margin: 0;
}
.drawer-footer {
  display: flex;
  justify-content: flex-end;
  gap: 10px;
  padding: 16px 20px;
  border-top: 1px solid var(--border-default);
}
.drawer-btn {
  height: 38px;
  padding: 0 20px;
  border-radius: 8px;
  border: none;
  font-size: 14px;
  cursor: pointer;
}
.drawer-btn.cancel {
  background: var(--bg-surface-hover);
  color: var(--text-secondary);
}
.drawer-btn.cancel:hover {
  background: var(--bg-surface-2);
  color: var(--text-primary);
}
.drawer-btn.save {
  background: var(--accent);
  color: var(--text-on-accent);
}
.drawer-btn.save:disabled {
  opacity: 0.6;
  cursor: not-allowed;
}
</style>
