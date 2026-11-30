import abc


class PicSpider(metaclass=abc.ABCMeta):
    @abc.abstractmethod
    def _PicSpider__initCfg(self):
        pass

    @abc.abstractmethod
    def _PicSpider__inputUrls(self):
        pass

    @abc.abstractmethod
    def _PicSpider__image_Splicing(self, img_1, img_2, flag, colnum):
        pass

    @abc.abstractmethod
    def _PicSpider__mymovefile(self, srcfile, dstpath, fname=None):
        pass

    @abc.abstractmethod
    def _PicSpider__urlBuilder(self, url, j, i):
        pass

    @abc.abstractmethod
    def _PicSpider__fileBuilder(self, j, i):
        pass

    @abc.abstractmethod
    def _PicSpider__download(self, url):
        pass

    @abc.abstractmethod
    def _PicSpider__merge(self):
        pass

    @abc.abstractmethod
    def _PicSpider__arrange(self, urlIndex):
        pass

    @abc.abstractmethod
    def start(self):
        pass
