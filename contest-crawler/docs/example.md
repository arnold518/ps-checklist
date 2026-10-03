curl -X POST "https://contest-crawler.arnoldpark03.workers.dev/enqueue/fetch/cf?token=CHANGE_ME_LONG_RANDOM" \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://codeforces.com/contest/2189",
    "outputKey": "test/cf.json"
  }'

curl -X POST "https://contest-crawler.arnoldpark03.workers.dev/enqueue/fetch/qoj?token=CHANGE_ME_LONG_RANDOM" \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://qoj.ac/contest/2700",
    "outputKey": "test/qoj.json"
  }'

https://qoj.ac/contest/2814?v=1
https://qoj.ac/contest/2700

curl -X POST "https://contest-crawler.arnoldpark03.workers.dev/enqueue/fetch/boj?token=CHANGE_ME_LONG_RANDOM" \
  -H "Content-Type: application/json" \
  -d '{
    "url": "https://www.acmicpc.net/category/1126",
    "outputKey": "test/boj.json"
  }'

https://www.acmicpc.net/category/detail/4608
https://www.acmicpc.net/category/969
https://www.acmicpc.net/category/detail/3570
https://www.acmicpc.net/category/1126

curl -X POST "https://contest-crawler.arnoldpark03.workers.dev/enqueue/load/icpc?token=CHANGE_ME_LONG_RANDOM" \
  -H "content-type: application/json" \
  -d '{
    "id": "ICPC > Regionals > Europe > Regionals > NWERC > 2020",
    "official_url": "https://2020.nwerc.eu/",
    "standing_url": "https://2020.nwerc.eu/standings/",
    "boj_url": "https://www.acmicpc.net/category/detail/2488",
    "cf_url": "https://codeforces.com/gym/103049",
    "qoj_url": "https://qoj.ac/contest/561",
    "statements_url": "https://2020.nwerc.eu/files/nwerc2020practice.pdf",
    "editorials_url": "https://2020.nwerc.eu/files/nwerc2020practice-slides.pdf"
  }'


curl -X POST "https://contest-crawler.arnoldpark03.workers.dev/enqueue/save?token=CHANGE_ME_LONG_RANDOM" \
  -H "content-type: application/json" \
  -d '{
    "url": "https://codeforces.com/contest/2190/standings", 
    "outputKey": "test/e.html"
  }'