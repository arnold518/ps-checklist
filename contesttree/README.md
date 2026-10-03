# Contest Tree Management

This directory contains the master contest tree structure files for each category.

## Files

- `icpc.json` - ICPC contest tree structure
- `olympiad.json` - Olympiad contest tree structure

## R2 Storage

Contest trees are stored in the `ps-checklist-data` R2 bucket at:
- `icpc/contesttree.json`
- `olympiad/contesttree.json`

## Scripts

### Upload to R2

```bash
# From the contesttree directory
cd /home/arnold/arnold/github/ps-checklist/contesttree

# Upload ICPC tree
npx wrangler r2 object put ps-checklist-data/icpc/contesttree.json \
  --file=./icpc.json \
  --content-type="application/json; charset=utf-8" \
  --remote

# Upload Olympiad tree
npx wrangler r2 object put ps-checklist-data/olympiad/contesttree.json \
  --file=./olympiad.json \
  --content-type="application/json; charset=utf-8" \
  --remote
```

### Download from R2

```bash
# Download ICPC tree
npx wrangler r2 object get ps-checklist-data/icpc/contesttree.json \
  --file=./icpc.json \
  --remote

# Download Olympiad tree
npx wrangler r2 object get ps-checklist-data/olympiad/contesttree.json \
  --file=./olympiad.json \
  --remote
```

### View in Browser

- ICPC: https://contest-crawler.arnoldpark03.workers.dev/obj/icpc/contesttree.json
- Olympiad: https://contest-crawler.arnoldpark03.workers.dev/obj/olympiad/contesttree.json

## Tree Structure Format

```
["CategoryName"
    ,["DirectoryName"
        ,"Contest ID String"
        ,"Another Contest ID"
    ]
    ,["AnotherDirectory"
        ,["NestedDirectory"
        ]
    ]
]
```

- First element of array is the node name
- String elements are contest IDs (leaf nodes)
- Array elements are subdirectories
- Contests within a category are sorted by year (descending)
