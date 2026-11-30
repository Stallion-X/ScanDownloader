import yaml

from PicSpiderTemplate import PicSpiderTemplate


class PicSpiderForKBR(PicSpiderTemplate):
    def _PicSpider__initCfg(self):
        f = open(r'kbr_spider.yml', encoding='utf-8')
        return yaml.load(f, Loader=yaml.FullLoader)

    def _PicSpider__urlBuilder(self, url, j, i):
        self.headers = {
            'Accept': 'image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8',
            'Accept-Encoding': 'gzip, deflate, br',
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
                          'Chrome/106.0.0.0 Safari/537.36',
            'Cookie': '_ga=YOUR_GA; _gid=YOUR_GID; '
                      'PHPSESSID=YOUR_PHPSESSID',  # 换成你自己浏览器里 viewerd.kbr.be 的 Cookie
            'Referer': 'https://viewerd.kbr.be/gallery.php?map='+url.split('display')[1].split('zoomtiles')[0][1:]
        }
        return url + '2-' + str(j) + '-' + str(i)

    def _PicSpider__fileBuilder(self, j, i):
        return '2-' + str(j) + '-' + str(i)
