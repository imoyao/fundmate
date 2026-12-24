import App from "./App.vue";
import router from "./router";
import { setupStore } from "@/store";
import { getPlatformConfig } from "./config";
import { MotionPlugin } from "@vueuse/motion";
import { useEcharts } from "@/plugins/echarts";
import { initFeedlogWidget } from "@/plugins/feedlog";
import { createApp, type Directive } from "vue";
import { useElementPlus } from "@/plugins/elementPlus";
import { injectResponsiveStorage } from "@/utils/responsive";
import { redirectLegacyUrlToHash } from "@/utils/appUrl";

import Table from "@pureadmin/table";
// import PureDescriptions from "@pureadmin/descriptions";

// 引入重置样式
import "./style/reset.scss";
// 导入公共样式（index.scss → @import design-tokens.css → @import colors.css，
// 配色方案已随之加载，此处不再重复导入 colors.css：#1602）
import "./style/index.scss";
// 一定要在main.ts中导入tailwind.css，防止vite每次hmr都会请求src/style/index.scss整体css文件导致热更新慢的问题
import "./style/tailwind.css";
// Element Plus 样式已通过 unplugin-element-plus 按需引入，不再全量加载
// import "element-plus/dist/index.css";
// unplugin-element-plus 对 ElMessage/ElMessageBox/ElNotification 三个命令式组件
// 的样式映射有遗漏（曾误判为"无对应样式文件"），这里显式补全，否则 toast/弹窗
// 退化为 static 定位进入文档流，撑开页面出现多余滚动条。
// 样式文件从 element-plus/theme-chalk 复制到 src/style（裸路径 import 会被
// code-inspector 包裹导致不生效，相对路径才可靠）
import "./style/el-message.css";
import "./style/el-message-box.css";
import "./style/el-notification.css";
import "./style/el-tooltip.css";
import "@/style/theme.scss"; // 确保在 Element Plus 之后加载
// 导入字体图标
import "./assets/iconfont/iconfont.js";
import "./assets/iconfont/iconfont.css";
import { addCollection } from "@iconify/vue";
import { icons as epIcons } from "@iconify-json/ep";
addCollection(epIcons);

// 旧式「路径式」回链归一化（邮件/书签里的 `/reset-password?code=…`）：
// hash 模式下 pathname 命中而 hash 为空，vue-router 会按根路由处理，已登录时被守卫送去
// `/welcome`，地址栏出现 `/reset-password#/welcome` 这种畸形 URL（2026-10-24 实测）。
// 注意执行时机：`import router from "./router"` 在模块求值阶段就建好了 hash history，
// 并已把空 hash 规整成 `#/`（浏览器实测导航序列：`/reset-password` → `/reset-password#/`），
// 所以这里读到的 hash 往往是 `#/` 而不是空串。`toHashUrl` 因此把 `#/` 与空 hash 等价处理，
// 否则这条兜底会直接失效。必须早于 createApp / router.isReady 执行 —— 装配之后再改，
// 路由已按 `/` 跑完首轮导航并完成重定向。
redirectLegacyUrlToHash();

const app = createApp(App);

// 自定义指令
import * as directives from "@/directives";
Object.keys(directives).forEach(key => {
  app.directive(key, (directives as { [key: string]: Directive })[key]);
});

// 全局注册@iconify/vue图标库
import {
  IconifyIconOffline,
  IconifyIconOnline,
  FontIcon
} from "./components/ReIcon";
app.component("IconifyIconOffline", IconifyIconOffline);
app.component("IconifyIconOnline", IconifyIconOnline);
app.component("FontIcon", FontIcon);

// 全局注册按钮级别权限组件
import { Auth } from "@/components/ReAuth";
import { Perms } from "@/components/RePerms";
app.component("Auth", Auth);
app.component("Perms", Perms);

// 全局注册vue-tippy
import "tippy.js/dist/tippy.css";
import "tippy.js/themes/light.css";
import VueTippy from "vue-tippy";
app.use(VueTippy);

getPlatformConfig(app).then(async config => {
  setupStore(app);
  app.use(router);
  await router.isReady();
  injectResponsiveStorage(app, config);
  app.use(MotionPlugin).use(useElementPlus).use(Table).use(useEcharts);
  // .use(PureDescriptions)
  app.mount("#app");
  // FeedLog 反馈 widget（#1997）：必须在 mount 之后、且 injectResponsiveStorage
  // 已应用存储的主题偏好之后调——插件初值读 <html> 的 dark class，早于它会拿到
  // 系统偏好而不是用户偏好。游客模式，无后端依赖。
  initFeedlogWidget();
  // 申请持久化存储（2026-12-15 偏好上云的本地侧加固）：未申请 persist() 的站点，
  // 磁盘紧张时 Chromium 可能整站驱逐其 IndexedDB / localStorage——这就是
  // 「本地保存的配置过几天失效」的根因之一。核心场景下浏览器会批准；
  // 被拒绝或 API 缺失都不影响功能（云端 user_preferences 才是真相层）。
  navigator.storage?.persist?.().catch(() => {
    /* 申请失败静默：本地缓存被驱逐时由云端同步兜底恢复 */
  });
});
