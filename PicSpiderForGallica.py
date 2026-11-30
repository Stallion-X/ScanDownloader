import time

import requests
import yaml

from PicSpiderTemplate import PicSpiderTemplate


class PicSpiderForGallica(PicSpiderTemplate):
    def _PicSpider__initCfg(self):
        f = open(r'gallica_spider.yml', encoding='utf-8')
        return yaml.load(f, Loader=yaml.FullLoader)

    def _PicSpider__urlBuilder(self, url, j, i):
        return f'{url}{j},{i},256,256/256,/0/native'

    def _PicSpider__fileBuilder(self, j, i):
        return f'{j},{i}'

    def _PicSpider__download(self, url):
        jflag = 0
        iflag = 0
        for j in list(range(0, self._PicSpiderTemplate__max_width + 1, 256)) + [self._PicSpiderTemplate__max_width]:
            i = 0
            now_i = 0
            while i < self._PicSpiderTemplate__max_height:
                try:
                    if not self._PicSpiderTemplate__switch_proxies:
                        response = self._PicSpiderTemplate__session.get(str(self._PicSpider__urlBuilder(url, j, i)) + '.jpg',
                                                      headers=self.headers, timeout=(10, 20))
                    else:
                        response = self.__session.get(str(self._PicSpider__urlBuilder(url, j, i)) + '.jpg',
                                                      headers=self.headers, timeout=(10, 20), proxies=self.__proxies)
                    if response.status_code == 200:
                        with open(self._PicSpiderTemplate__temppath + self._PicSpider__fileBuilder(j, i) + '.jpg', 'wb') as f:
                            f.write(response.content)
                            f.close()
                        now_i = i
                        print(str(self._PicSpider__fileBuilder(j, i)) + 'success')
                    else:
                        print(str(self._PicSpider__fileBuilder(j, i)) + 'not exist')
                        if iflag == 0 and (i > self._PicSpiderTemplate__min_height or j > self._PicSpiderTemplate__min_width):
                            iflag = 1
                            self.__max_height = i - 1
                            print('change height to ' + str(self._PicSpiderTemplate__max_height))
                            break
                        elif i <= self._PicSpiderTemplate__min_height and j <= self._PicSpiderTemplate__min_width:
                            i = 0
                            print('server error')
                            continue
                        elif jflag == 1:
                            break
                        else:
                            jflag = 1
                            self._PicSpiderTemplate__max_width = j - 1
                            print('change width to ' + str(self._PicSpiderTemplate__max_width))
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
                    i = min(i + 256, self._PicSpiderTemplate__max_height)
            if jflag == 1:
                break

    def _PicSpider__merge(self):
        for j in list(range(0, self._PicSpiderTemplate__max_width, 256)) + [self._PicSpiderTemplate__max_width]:
            for i in list(range(0, self._PicSpiderTemplate__max_height, 256)) + [self._PicSpiderTemplate__max_height]:
                if i == 0:
                    self._PicSpider__image_Splicing(self._PicSpiderTemplate__temppath + self._PicSpider__fileBuilder(j, i) + '.jpg',
                                                    self._PicSpiderTemplate__temppath + self._PicSpider__fileBuilder(j,
                                                                                                   i + 256) + '.jpg',
                                                    'y', j)
                else:
                    self._PicSpider__image_Splicing(self._PicSpiderTemplate__temppath + 'joint' + str(j) + '.jpg',
                                                    self._PicSpiderTemplate__temppath + self._PicSpider__fileBuilder(j,
                                                                                                   i + 256) + '.jpg',
                                                    'y', j)
            if j != 0:
                self._PicSpider__image_Splicing(self._PicSpiderTemplate__temppath + 'joint' + str(j - 256) + '.jpg',
                                                self._PicSpiderTemplate__temppath + 'joint' + str(j) + '.jpg', 'x', j)