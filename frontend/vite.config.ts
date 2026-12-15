import { getPluginsList } from "./build/plugins";
import { include, exclude } from "./build/optimize";
import { type UserConfigExport, type ConfigEnv, loadEnv } from "vite";
import {
  root,
  alias,
  wrapperEnv,
  pathResolve,
  __APP_INFO__
} from "./build/utils";

export default ({ mode }: ConfigEnv): UserConfigExport => {

  const env = loadEnv(mode, root);
  const { VITE_CDN, VITE_PORT, VITE_COMPRESSION, VITE_PUBLIC_PATH } =
    wrapperEnv(env);
  return {
    base: VITE_PUBLIC_PATH,
    root,
    resolve: {
      alias
    },
    // 服务端渲染
    server: {
      // 端口号
      port: VITE_PORT,
      host: "0.0.0.0",
      // 本地跨域代理 https://cn.vitejs.dev/config/server-options.html#server-proxy
      proxy: {
        "/api": {
          // 后端地址：可用 VITE_API_TARGET 覆盖（便于并行跑多套实例 / worktree 预览），
          // 未配置时保持原默认值，行为不变。
          target: env.VITE_API_TARGET || "http://127.0.0.1:8000",
          changeOrigin: true,
          // 如果后端没有 /api 前缀，可以 rewrite 去掉
          // rewrite: (path) => path.replace(/^\/api/, '')
        },
        // 探市「国家队ETF」档：da.cony.fun 未开放 CORS（无 ACAO + connect-src 'self'），
        // 浏览器无法直连，故用同源转发取它的静态 JSON。仅开发期代理；
        // 生产由根 vercel.json 的外部 rewrite 承接（纯转发，不写业务后端、不落库）。
        "/ext-cony": {
          target: "https://da.cony.fun",
          changeOrigin: true,
          rewrite: path => path.replace(/^\/ext-cony/, "/etf"),
        },
        // 国家队「信号监控」第三源 fundfof：上游 openresty 重复注入两个
        // Access-Control-Allow-Origin 头（'*, *'），浏览器 CORS 校验直接拒绝
        // （net::ERR_FAILED），curl / node 不执行 CORS 故测不出。同源转发绕开
        // 浏览器 CORS（与 /ext-cony 同款）：仅开发期代理，生产由根 vercel.json
        // 的外部 rewrite 承接（纯转发，不写业务后端、不落库）。
        "/ext-fundfof": {
          target: "https://www.fundfof.com",
          changeOrigin: true,
          rewrite: path => path.replace(/^\/ext-fundfof/, ""),
        },
      },
      // 预热文件以提前转换和缓存结果，降低启动期间的初始页面加载时长并防止转换瀑布
      // 必须用 ** 递归到子目录：路由实际位于 src/views/asset/ledgers/ 这类嵌套目录下，
      // 原先的 `/*` 只匹配直接子级，预热几乎没覆盖到真实页面，首次进页面仍在现场编译。
      warmup: {
        clientFiles: [
          "./index.html",
          "./src/{views,components}/**/*.{vue,ts,tsx}"
        ]
      }
    },
    plugins: getPluginsList(VITE_CDN, VITE_COMPRESSION),
    // https://cn.vitejs.dev/config/dep-optimization-options.html#dep-optimization-options
    optimizeDeps: {
      include,
      exclude
    },
    build: {
      // https://cn.vitejs.dev/guide/build.html#browser-compatibility
      target: "es2015",
      sourcemap: false,
      // 消除打包大小超过500kb警告
      chunkSizeWarningLimit: 4000,
      rollupOptions: {
        input: {
          index: pathResolve("./index.html", import.meta.url)
        },
        // 静态资源分类打包
        output: {
          chunkFileNames: "static/js/[name]-[hash].js",
          entryFileNames: "static/js/[name]-[hash].js",
          assetFileNames: "static/[ext]/[name]-[hash].[ext]",
          // 手动分包：将大依赖独立拆分，降低 Rollup 合并阶段内存峰值
          manualChunks: {
            // Vue 生态核心
            vue: ["vue", "vue-router", "pinia", "@vueuse/core", "@vueuse/motion"],
            // Element Plus UI 框架
            elementPlus: ["element-plus", "@element-plus/icons-vue"],
            // ECharts 图表库（按需引入后体积减小，但仍独立分包）
            echarts: ["echarts", "vue-echarts"],
            // PureAdmin 表格/描述组件
            pureAdmin: ["@pureadmin/table", "@pureadmin/utils"],
            // 工具库集合
            utils: ["axios", "dayjs", "qs", "mitt", "js-cookie", "pinyin-pro", "sortablejs", "localforage", "nprogress"],
          }
        }
      }
    },
    define: {
      __INTLIFY_PROD_DEVTOOLS__: false,
      __APP_INFO__: JSON.stringify(__APP_INFO__)
    }
  };
};
