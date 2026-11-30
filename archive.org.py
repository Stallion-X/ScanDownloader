import requests
from requests.adapters import HTTPAdapter

session = requests.Session()
session.mount('http://', HTTPAdapter(max_retries=320))
session.mount('https://', HTTPAdapter(max_retries=320))
proxies = {'http': 'http://127.0.0.1:10809', 'https': 'http://127.0.0.1:10809'}
headers = {
    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) '
                          'Chrome/106.0.0.0 Safari/537.36',
}
dst_dir = './result/'
url_prefix = 'https://ia601601.us.archive.org/BookReader/BookReaderImages.php?zip=/5/items/cd_centones-meae-urbi_onute-narbutaite-rigina-macite-ignas-misir/cd_centones-meae-urbi_onute-narbutaite-rigina-macite-ignas-misir_jp2.zip&file=cd_centones-meae-urbi_onute-narbutaite-rigina-macite-ignas-misir_jp2/cd_centones-meae-urbi_onute-narbutaite-rigina-macite-ignas-misir'
other_params = '&id=cd_centones-meae-urbi_onute-narbutaite-rigina-macite-ignas-misir&scale=1&rotate=0&scale=1&rotate=0'

def download_image(i):
    url = url_prefix + '_' + str(i).zfill(4) + '.jp2&' + other_params
    print(url)
    response = session.get(url, headers=headers, timeout=(10, 20), proxies=proxies)
    if response.status_code == 200:
        with open(dst_dir + str(i) + '.jpg', 'wb') as f:
            f.write(response.content)
            f.close()
        print(str(i) + ' success')

if __name__ == '__main__':
    for i in range(23):
        download_image(i)