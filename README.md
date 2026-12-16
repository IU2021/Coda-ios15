# Coda-ios15

Coda v0.1.7（Wow-CaiCai/Coda，AGPL-3.0）iOS 15 移植云编译仓库。

- Workflow 克隆上游 v0.1.7，运行根目录 `patch_ios15.py` 降 deployment target 到 15 并加兼容垫片，再用 GitHub Actions macOS runner 编译未签名 IPA。
- 产物 artifact：`Coda-ios15-unsigned`（内含 `Coda-0.1.7-iOS15-unsigned.ipa`），巨魔安装。
- 砍掉/降级：导航改 NavigationView 兼容栈、听歌趋势图改简易柱状、部分修饰符（毛玻璃工具栏、滚动隐藏键盘、数字滚动动画等）降级为无操作、分享改系统分享面板、ImageRenderer 改截图渲染。
- 后续迭代只需改 `patch_ios15.py` 推送即可触发新编译。
