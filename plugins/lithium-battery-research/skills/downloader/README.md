# Downloader

Downloader 用于准备合法开放获取文件，或用户已授权浏览器会话中可获取的文件。资源入口仅由用户在运行时提供；插件不分发任何组织预设或认证端点。

浏览器/CDP 后端为实验能力，因为外部代理尚无已确认的权威来源、固定提交、许可证或可复现安装流程。每次运行都必须显式添加 `--experimental-cdp`。

遇到登录、CAPTCHA、人机检查、Turnstile、滑块、WAF、Cloudflare 或其他验证页面时，立即停止自动交互并保留标签页供用户处理。Skill 不读取凭据、cookie、token、浏览器 profile、local storage 或身份验证答案。
