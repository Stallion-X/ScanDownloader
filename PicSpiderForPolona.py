import yaml

from PicSpiderTemplate import PicSpiderTemplate


class PicSpiderForPolona(PicSpiderTemplate):
    def _PicSpider__initCfg(self):
        f = open(r'polona_spider.yml', encoding='utf-8')
        return yaml.load(f, Loader=yaml.FullLoader)

    def _PicSpider__urlBuilder(self, url, j, i):
        return url + str(j) + '_' + str(i)

    def _PicSpider__fileBuilder(self, j, i):
        return str(j) + '_' + str(i)
