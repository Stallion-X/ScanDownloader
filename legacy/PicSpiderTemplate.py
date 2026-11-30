import os
import shutil
import time
import requests
import yaml
from PIL import Image
from requests.adapters import HTTPAdapter
from PicSpider import PicSpider


class PicSpiderTemplate(PicSpider):
    def __init__(self):
        self.__config = self._PicSpider__initCfg()
        self.__list1 = []
        self.__session = requests.Session()
        self.__session.mount('http://', HTTPAdapter(max_retries=320))
        self.__session.mount('https://', HTTPAdapter(max_retries=320))
        self.__temppath = self.__config['temppath']
        self.__offset = self.__config['offset']
        self.__min_width = self.__config['min_width']
        self.__min_height = self.__config['min_height']
        self.__max_width = self.__config['max_width']
        self.__max_height = self.__config['max_height']
        self.__src_dir = self.__temppath
        self.__dst_dir = self.__config['dst_dir']  # 目的路径记得加斜杠
        Image.MAX_IMAGE_PIXELS = None
        self.headers = {
            'Accept': 'image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8',
            'Accept-Encoding': 'gzip, deflate, br',
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
                          'Chrome/106.0.0.0 Safari/537.36'
        }
        self.__proxies = {'http': self.__config['http_proxies'], 'https': self.__config['https_proxies']}
        self.__switch_proxies = False
        if self.__config['switch_proxies'] == 'on':
            self.__switch_proxies = True
        elif self.__config['switch_proxies'] == 'off':
            self.__switch_proxies = False

    def _PicSpider__initCfg(self):
        f = open(r'default.yml', encoding='utf-8')
        return yaml.load(f, Loader=yaml.FullLoader)

    def _PicSpider__inputUrls(self):
        s = input()
        self.__list1 = s.split('\n')

    def _PicSpider__image_Splicing(self, img_1, img_2, flag, colnum):
        img1 = Image.open(img_1)
        img2 = Image.open(img_2)
        size1, size2 = img1.size, img2.size
        if flag == 'x':
            joint = Image.new("RGB", (size1[0] + size2[0], size1[1]))
            loc1, loc2 = (0, 0), (size1[0], 0)
        else:
            joint = Image.new("RGB", (size1[0], size2[1] + size1[1]))
            loc1, loc2 = (0, 0), (0, size1[1])
        joint.paste(img1, loc1)
        joint.paste(img2, loc2)
        joint.save('./temp/joint' + str(colnum) + '.jpg')

    # srcfile 需要复制、移动的文件
    # dstpath 目的地址
    def _PicSpider__mymovefile(self, srcfile, dstpath, fname=None):  # 移动函数
        if not os.path.isfile(srcfile):
            print("%s not exist!" % srcfile)
        else:
            if fname is None:
                fpath, fname = os.path.split(srcfile)  # 分离文件名和路径
            else:
                fpath = os.path.split(srcfile)
            if not os.path.exists(dstpath):
                os.makedirs(dstpath)  # 创建路径
            shutil.move(srcfile, dstpath + fname)  # 移动文件
            print("move %s -> %s" % (srcfile, dstpath + fname))

    def _PicSpider__urlBuilder(self, url, j, i):
        pass

    def _PicSpider__fileBuilder(self, j, i):
        pass

    def _PicSpider__download(self, url):
        jflag = 0
        iflag = 0
        for j in range(0, self.__max_width + 1):
            i = 0
            now_i = 0
            while i < self.__max_height + 1:
                try:
                    if not self.__switch_proxies:
                        response = self.__session.get(str(self._PicSpider__urlBuilder(url, j, i)) + '.jpg',
                                                      headers=self.headers, timeout=(10, 20))
                    else:
                        response = self.__session.get(str(self._PicSpider__urlBuilder(url, j, i)) + '.jpg',
                                                      headers=self.headers, timeout=(10, 20), proxies=self.__proxies)
                    if response.status_code == 200:
                        with open(self.__temppath + self._PicSpider__fileBuilder(j, i) + '.jpg', 'wb') as f:
                            f.write(response.content)
                            f.close()
                        now_i = i
                        print(str(self._PicSpider__fileBuilder(j, i)) + 'success')
                    else:
                        print(str(self._PicSpider__fileBuilder(j, i)) + 'not exist')
                        if iflag == 0 and (i > self.__min_height or j > self.__min_width):
                            iflag = 1
                            self.__max_height = i - 1
                            print('change height to ' + str(self.__max_height))
                            break
                        elif i <= self.__min_height and j <= self.__min_width:
                            i = 0
                            print('server error')
                            continue
                        elif jflag == 1:
                            break
                        else:
                            jflag = 1
                            self.__max_width = j - 1
                            print('change width to ' + str(self.__max_width))
                            break
                    # r = random.randint(1, 2)
                    # time.sleep(r)
                except requests.exceptions.RequestException as e:
                    if now_i > 0:
                        i = now_i
                    else:
                        i = 0
                    print(str(self._PicSpider__fileBuilder(j, i)) + 'network error')
                    print(e)
                    print(time.strftime('%Y-%m-%d %H:%M:%S'))
                else:
                    i = i + 1
            if jflag == 1:
                break

    def _PicSpider__merge(self):
        for j in range(0, self.__max_width + 1):
            for i in range(0, self.__max_height):
                if i == 0:
                    self._PicSpider__image_Splicing(self.__temppath + self._PicSpider__fileBuilder(j, i) + '.jpg',
                                                    self.__temppath + self._PicSpider__fileBuilder(j, i + 1) + '.jpg',
                                                    'y', j)
                else:
                    self._PicSpider__image_Splicing(self.__temppath + 'joint' + str(j) + '.jpg',
                                                    self.__temppath + self._PicSpider__fileBuilder(j, i + 1) + '.jpg',
                                                    'y', j)
            if j != 0:
                self._PicSpider__image_Splicing(self.__temppath + 'joint' + str(j - 1) + '.jpg',
                                                self.__temppath + 'joint' + str(j) + '.jpg', 'x', j)

    def _PicSpider__arrange(self, urlIndex):
        self._PicSpider__mymovefile(self.__src_dir + 'joint' + str(self.__max_width) + '.jpg', self.__dst_dir,
                                    str(urlIndex + self.__offset) + '.jpg')  # 移动文件
        shutil.rmtree(self.__temppath)
        print('success' + str(urlIndex + self.__offset))

    def start(self):
        self._PicSpider__inputUrls()
        for urlIndex in range(len(self.__list1)):
            if not os.path.exists(self.__temppath):
                os.mkdir(self.__temppath)
            url = self.__list1[urlIndex]
            self.__min_width = self.__config['min_width']
            self.__min_height = self.__config['min_height']
            self.__max_width = self.__config['max_width']
            self.__max_height = self.__config['max_height']
            self._PicSpider__download(url)
            self._PicSpider__merge()
            self._PicSpider__arrange(urlIndex)
