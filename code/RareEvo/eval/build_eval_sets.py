"""Reproducible, same-source regression sets. Never use prediction files as labels."""
import csv, json, random, re, hashlib
from collections import defaultdict
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
DATA=ROOT/'data/processed'
SEED=42

def save(name,rows):
    p=DATA/(name+'.jsonl')
    tmp=p.with_suffix('.tmp')
    tmp.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in rows),encoding='utf8')
    tmp.replace(p)
    print(name,len(rows),hashlib.md5(p.read_bytes()).hexdigest())

def main():
    rng=random.Random(SEED)
    m=json.loads((DATA/'kb/manifest.json').read_text(encoding='utf8'))
    source=ROOT/'data/raw/phenotype.hpoa'
    def positives():
        with source.open(encoding='utf8') as f:
            for r in csv.DictReader((l for l in f if not l.startswith('#')),delimiter='\t'):
                if r['aspect']=='P' and not r['qualifier'] and r['frequency']!='HP:0040285':
                    yield r
    diseases=sorted({r['database_id'] for r in positives()})
    scope=set(rng.sample(diseases,150))
    gold={}
    for r in positives():
        d,h=r['database_id'],r['hpo_id']
        if d in scope:
            gold.setdefault((d,h),dict(disease_id=d,phenotype_id=h,source='phenotype.hpoa',reference=r['reference'],evidence=r['evidence'],frequency=r['frequency']))
    std={}
    for k,v in sorted(m.items()):
        if v['layer']!='standard' or not v.get('disease_id'):continue
        labels={}
        for i,p in enumerate(v['paragraphs']):
            cells=[t.strip() for t in p.split('|')]
            if len(cells)>=7 and re.fullmatch(r'HP:\d{7}',cells[1]) and re.search('[一-龥]',cells[2]) and 'ev:HPOA:' in p:
                labels[cells[1]]=(cells[2],dict(doc_id=k,paragraph_index=i))
        std[k]=labels
    cases=[]
    seen=set()
    for k,v in sorted(m.items()):
        if v['layer']!='business':continue
        sk=k.replace('biz-','std-',1)
        if sk not in std:continue
        d=m[sk]['disease_id']
        if d in seen:continue
        hp=list(dict.fromkeys(re.findall(r'←\s*(HP:\d{7})','\n'.join(v['paragraphs']))))
        valid=[h for h in hp if h in std[sk] and v['disease_zh'] not in std[sk][h][0]]
        if len(valid)<3:continue
        subset=rng.sample(valid,min(5,len(valid)))
        q='模拟病例。主要表现为'+'、'.join(std[sk][h][0] for h in subset)+'。请列出需进一步鉴别的疾病及依据。'
        if re.search('HP:|OMIM:|ORPHA:|CN-RD-|证据锚点',q) or v['disease_zh'] in q:continue
        cases.append(dict(query=q,gold_disease_id=d,gold_hpo_ids=subset,gold_passages=[std[sk][h][1] for h in subset],source_case=k,synthetic=True))
        seen.add(d)
    rng.shuffle(cases)
    cases=cases[:60]
    held={r['gold_disease_id'] for r in cases}
    queries=[]
    for k,labels in std.items():
        if m[k]['disease_id'] in held:continue
        for h,(label,ref) in labels.items():
            queries.append(dict(query=m[k]['disease_zh']+'是否有关联表型'+label+'？',mention=label,gold_hpo_ids=[h],gold_passages=[ref]))
    rng.shuffle(queries)
    selected=[]
    used=set()
    for q in queries:
        h=q['gold_hpo_ids'][0]
        if h not in used:
            selected.append(q)
            used.add(h)
        if len(selected)==120:break
    assert len(selected)==120 and len(cases)>=50 and len(gold)>=100
    for name,rows in [('gold',[gold[k] for k in sorted(gold)]),('retrieval_eval',selected),('e2e_eval',cases)]:
        for i,r in enumerate(rows,1):r['sample_id']=f'{name}-{i:05}'
        save(name,rows)

if __name__=='__main__':main()

