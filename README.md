# ScanDownloader

把数字图书馆里的扫描件(乐谱、手稿等)整本下载下来的 Windows 小工具。粘贴链接,点"开始",就能得到每一页的原图,并打包成 zip、图片文件夹或 PDF。

## 功能

- **Gallica(法国国家图书馆)**:通过 IIIF 接口下载每页的全分辨率原图。
- **Belgica(比利时皇家图书馆 KBR)**:馆藏记录页 `https://belgica.kbr.be/BELGICA/doc/SYRACUSE/...`、`https://uurl.kbr.be/...` 或查看器链接都可以。一条记录有多个分册时按顺序合成一个文档。查看器只提供 768 像素的切片,程序下载全分辨率的切片再拼成整页。
- **Polona(波兰国家图书馆)**:`https://polona.pl/item/...`、`https://polona.pl/item-view/...` 或 `https://polona.pl/preview/...`,通过 IIIF 下载每页原图。
- **Internet Archive(archive.org)**:`https://archive.org/details/<条目名>`。条目里有页面扫描包(`*_jp2.zip`)的图书都能下,每页通过 IIIF 取全尺寸 JPEG;只有文字或音频的条目会提示没有页面图片。书籍常同时带 `*_orig_jp2.tar`(未经裁切处理的原始扫描),它只作为"原始文件"选项使用,不会让页数翻倍。
- **Digital Commonwealth(马萨诸塞州数字库)**:`https://www.digitalcommonwealth.org/book_viewer/commonwealth:<编号>`、`search/commonwealth:<编号>` 或 `https://ark.digitalcommonwealth.org/ark:/50959/<编号>` 都可以(链接末尾的 `#?xywh=...` 会被忽略)。按 IIIF 清单逐页下载全尺寸 JPEG;勾选"原始文件"时改下站点公开的 JP2 衍生文件(每页约 20 MB,有损压缩,比 JPEG 更接近原稿)。站点的 TIFF 母版需要验证码,下载不了。
- **Indigo 数字库(hgz.eindigo.net)**:记录页 `https://hgz.eindigo.net/?pr=i&id=...` 或查看器页 `?pr=iiif.v.a&id=...` 都可以,按 IIIF 清单逐页下载服务器上最高质量的 JPEG。
- **Schott Music 乐谱预览**:`https://www.schott-music.com/en/pdfpreview/index/view/id/...` 这类预览页。下载预览服务器生成的 XOD 文件,再直接转成 PDF:封面文字可选中,谱页是原始分辨率的扫描图,不重新渲染。
- **图片版本(可选)**:设置里可以勾选"无损 PNG"和"原始文件",默认都不勾(下 JPEG)。
  - 无损 PNG:Gallica、Polona 和 archive.org 支持,体积约 3 到 10 倍(Gallica 约 3.5 倍,其余约 10 倍)。Polona 生成 PNG 很慢,每页约 1.5 到 3 分钟,建议把超时调到 300 秒以上;Gallica 约 30 秒一页,默认超时够用。
  - 原始文件:archive.org 和 Digital Commonwealth 支持。archive.org 直接下载扫描包里的 JP2 文件,不再经过 IIIF 重新编码,书籍有 `*_orig_jp2.tar` 时取未经处理的原始扫描,否则取 `*_jp2.zip` 里的 JP2;Digital Commonwealth 取站点公开的 JP2 衍生文件。
  - 同时勾选时用原始文件;不支持的站点不受影响。zip 和文件夹原样保存,PDF 能直接嵌入 PNG 和 JP2。
- **并发**:单个文档的多页并发下载,也可以同时下载多个文档。
- **断点续传**:已下好的页会跳过,中断后重新开始只补缺的页。
- **校验**:每页检查是不是完整的 JPEG,不完整就自动重试;zip 打包后逐项校验。
- **代理**:不使用 / 系统代理 / 自定义,默认是 `http://127.0.0.1:10809`。
- **被 Cloudflare 拦截时**:可以导入浏览器的 Cookie,见下文。
- **插件**:把一个 `.py` 文件放进 exe 旁边的 `providers\` 文件夹,就能支持新网站,不用重新打包。

## 使用

1. 从 [Releases](https://github.com/Stallion-X/ScanDownloader/releases/latest) 下载 `ScanDownloader.exe`。它是单个文件,不需要安装 Python;也可以按下文"从源码运行和构建"自己打包。exe 没有数字签名,第一次运行时 Windows SmartScreen 可能会拦,点"更多信息"→"仍要运行"即可。
2. 双击运行,在"下载链接"里每行粘贴一个链接,比如 `https://gallica.bnf.fr/ark:/12148/btv1b108641762/f1.item`。
3. 按需修改设置,点"开始"。
4. 设置在关闭窗口时保存到 exe 旁边的 `config.json`,日志写在 `scandl.log`。

## 网站拒绝访问时:导入浏览器 Cookie

Gallica 和 Schott Music 会用 Cloudflare 拦截非浏览器的请求,表现为一直返回 403。这时:

1. 用 Chrome 打开该网站,等验证通过、页面正常显示。
2. 按 F12 打开开发者工具,切到"网络"面板,刷新页面。
3. 对该网站的任意一条请求点右键,选"复制" → "复制为 cURL (bash)"。
4. 在程序里点"导入浏览器 Cookie...",粘贴后点"导入"。

几点说明:

- Cookie 保存在 exe 旁边的 `cookies.json`。它相当于你在该网站的登录凭据,不要发给别人。
- Cookie 只通过 https 发给导入时的那个网站及其子域名。
- 网站返回的新 Cookie 会自动更新进去;如果又被拦,最多重试 2 次就停下,并提示重新导入。重新导入后立即生效,正在进行的下载不用重开。

## Schott Music 预览

- 粘贴预览页链接即可,例如 `https://www.schott-music.com/en/pdfpreview/index/view/id/151882/`。语言前缀(`/en/`、`/de/` 等)不影响结果。
- 需要先按上一节导入 `www.schott-music.com` 的 Cookie。
- 结果总是一个 PDF,"输出格式"设置对它不起作用;勾选"保留页面文件夹"时,原始 `.xod` 也会留下。
- 预览服务器要先把文档转换一次,第一次下载某份预览可能要多等十几秒。
- 整份预览是一个文件(几 MB 到几十 MB),要在"超时(秒)"内下完;网速慢时把超时调大。
- 这是出版社公开的预览版,通常带水印,请只用于个人翻阅。

## 插件

程序第一次运行时会在 `providers\` 里生成一份 `README.txt`,写明插件的约定。最小的例子:

```python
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
```

插件只负责把链接解析成每一页的图片地址,下载、重试、断点续传和打包都由程序完成。插件是普通的 Python 代码,和程序有相同的权限,只放你信任的文件。

## 从源码运行和构建

需要 Windows 和 Python 3.12。

```powershell
python -m pip install "curl_cffi==0.17.0" pillow img2pdf "pymupdf>=1.26,<2" pytest pyinstaller
python app.py          # 直接运行
python -m pytest       # 跑测试
.\build.ps1            # 打包成 ScanDownloader.exe,输出在仓库根目录
```

## 目录结构

| 路径 | 内容 |
| --- | --- |
| `app.py` | 入口:日志、配置、插件加载,启动窗口 |
| `scandl/` | 下载核心:配置、HTTP、下载引擎、任务队列、打包、插件加载 |
| `scandl/providers/` | 内置网站:Gallica、Schott Music、Belgica(KBR)、Polona、archive.org、hgz.eindigo.net、Digital Commonwealth |
| `gui/` | tkinter 界面 |
| `tests/` | pytest 测试 |
| `build.ps1` | PyInstaller 单文件打包脚本 |
| `legacy/` | 第一版存档,见下文 |

## 第一版(legacy/)

`legacy/` 里是早年手写的下载脚本,只做存档,不再维护:

- `PicSpiderTemplate.py` 按切片下载一页的各个小块,再拼成整页。
- `gallica.py`、`kbr.py`、`polona.py` 分别对应 Gallica、比利时皇家图书馆(KBR)、波兰数字图书馆(Polona),配置在同名的 `*_spider.yml` 里。这三个网站现在都由图形界面版内置支持。
- `archive.org.py` 下载单本 archive.org 图书的页面图片,现在也由图形界面版内置支持。

在 `legacy/` 目录里运行,依赖见 `legacy/requirements.txt`。

## 许可

[AGPL-3.0](LICENSE)。XOD 转 PDF 用的是 [PyMuPDF](https://github.com/pymupdf/PyMuPDF),它以 AGPL-3.0 发布,打包进 exe 后整个程序随之采用 AGPL-3.0。
