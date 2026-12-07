@echo off
rem 把 dsh-agiloop 插件同步进 DSH profile（安装的是拷贝，不是链接）。
rem 改完 plugin\ 下的文件跑一次，然后刷新页面 / 重启客户端。
setlocal
set SRC=%~dp0
set DST=%USERPROFILE%\.dsh\profiles\desktop\node_modules\dsh-agiloop
for %%f in (index.js client.js package.json cordis.patch.yml) do (
  copy /y "%SRC%%%f" "%DST%\%%f" >nul
  echo copied %%f
)
echo.
echo 下一步：在 DSH 里刷新页面（Ctrl+Shift+R）；客户端模块没更新就重启客户端。
