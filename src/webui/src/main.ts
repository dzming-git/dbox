import { createApp } from 'vue'
import { createPinia } from 'pinia'
import router, { ensureExtensionRoutes } from './router'
import './styles/theme.css'
import App from './App.vue'

const app = createApp(App)
const pinia = createPinia()

app.use(pinia)

// 不再 await ensureExtensionRoutes() 后才挂载。
// 路由表已有通用记录 path='/ext/:extId/:pathMatch(.*)*'，任意 /ext/<id> 无需 addRoute 就能匹配；
// ensureExtensionRoutes() 只是一次 /api/ui-extensions 往返，却挡在 app.use(router) 之前，
// 会把整条首屏链排在它后面，故改为后台补注册（只影响后续导航的 title）。
// 直接刷新非 /ext/ 前缀的插件路由（若有）仍由守卫 step4 的兜底重放覆盖。
ensureExtensionRoutes().catch(() => {})
app.use(router)
app.mount('#app')
