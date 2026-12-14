"""README text written into the providers folder on first run."""

from pathlib import Path

README_TEXT = """\
ScanDownloader 插件说明 (Plugin guide)
======================================

1. 位置
   把插件文件 (*.py) 放进本文件所在的 providers 文件夹 (与 ScanDownloader.exe 同级)。
   重启程序后自动加载。文件名以 _ 开头的文件会被忽略; 子文件夹不会被扫描。

2. 约定
   每个插件文件必须二选一:
     - 模块级变量  PROVIDER = 你的类()
     - 或函数      def register():  返回一个 provider 实例
   provider 必须有非空字符串属性 name (全局唯一, 重名的后者加载失败),
   并实现:
     matches(url) -> bool                     该网址是否由本插件处理
     resolve(url, http) -> Document           解析网址, 返回文档
     validate_page(data: bytes) -> bool       校验下载的页面 (BaseProvider 默认校验 JPEG)
   推荐继承 scandl.provider_api.BaseProvider, 只需实现 name / matches / resolve。

3. 数据结构 (scandl.types)
   Page(index, label, url, ext="jpg", tiles=None, lossless=None, original=None)
   Tiles(width, height, size, url)  url 含 {x} {y}: 网站只给切片时, 程序按格子下载并拼成整页
   Variant(url, ext)  同一页的另一种文件, 如 lossless=Variant(PNG 地址, "png"),
                      original=Variant(原始文件地址, "jp2")。用户在设置里勾选"无损 PNG"/"原始文件"时,
                      程序改下这个地址 (两个都勾选时原始文件优先)。ext 为 png 或 jp2 的页由程序自己
                      检查完整性, 其他后缀仍用 validate_page。
   Document(provider, doc_id, title, source_url, pages, headers={})
   http.get(url, headers=None, timeout_s=None) 返回 HttpResponse(status, content)。
   http.exchange(url, message, accept) 用于 WebSocket: 连接后发送 message,
   返回第一条 accept(收到的文本) 为真的消息; 不会发送 Cookie。

4. 分工
   下载、重试、断点续传、打包 (zip/文件夹/pdf) 全部由程序引擎完成。
   插件通常只需把页面解析成一组 Page 图片网址。
   如果文档只有 ext="xod" 的页面 (Apryse 预览格式), 程序会把它转换成 PDF。

5. 可导入的模块 (发布版 exe 中)
   额外已打包: html.parser, xml.etree.ElementTree, xml.dom.minidom, configparser,
   logging.handlers, uuid, urllib.robotparser。
   程序本身已带: json re html urllib.* base64 hashlib datetime itertools functools
   collections typing dataclasses enum zipfile io os pathlib, curl_cffi, scandl.*。
   使用其他标准库模块需要重新打包 (rebuild) 程序。

6. 错误
   插件加载失败 (语法错误、缺少模块、不符合约定等) 不会影响其他插件,
   错误信息会显示在程序日志中。

7. 安全
   插件就是普通 Python 代码, 拥有和本程序相同的权限。只放你自己写的或信任的文件。

Example
-------
    from scandl.provider_api import BaseProvider
    from scandl.types import Document, HttpClient, Page

    class Example(BaseProvider):
        name = "example"
        def matches(self, url: str) -> bool:
            return url.startswith("https://example.org/")
        def resolve(self, url: str, http: HttpClient) -> Document:
            pages = (Page(1, "1", "https://example.org/p1.jpg"),)
            return Document(self.name, "id1", "Title", url, pages)

    PROVIDER = Example()
"""

README_NAME = "README.txt"


def write_readme_if_missing(directory: Path) -> None:
    target = directory / README_NAME
    if target.exists():
        return
    target.write_text(README_TEXT, encoding="utf-8")
