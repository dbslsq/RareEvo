"""Transparent text-to-candidate baseline. Does not call Nexent or read business documents."""
import json,math,re,time
from collections import defaultdict
from pathlib import Path

def index(manifest):
    inv=defaultdict(dict)
    diseases=set()
    for key,doc in manifest.items():
        if doc['layer']!='standard' or not doc.get('disease_id'):continue
        disease=doc['disease_id']
        diseases.add(disease)
        for i,p in enumerate(doc['paragraphs']):
            cells=[s.strip() for s in p.split('|')]
            if len(cells)>=7 and re.fullmatch(r'HP:\d{7}',cells[1]) and cells[2] and 'ev:HPOA:' in p:
                inv[cells[2]][disease]=dict(doc_id=key,paragraph_index=i,hpo_id=cells[1])
    return inv,len(diseases)

def predict(query,inv,n):
    weights=defaultdict(float)
    evidence=defaultdict(list)
    for word in sorted(set(re.split('[。！？、，；]',query.replace('主要表现为','')))):
        hits=inv.get(word,{})
        for dis,ref in hits.items():
            weights[dis]+=math.log((n+1)/(1+len(hits)))+1
            evidence[dis].append(ref)
    return [dict(disease_id=d,score=round(weights[d],4),evidence=evidence[d])
            for d in sorted(weights,key=lambda d:(-weights[d],d))[:3]]

def main():
    root=Path('data/processed')
    inv,n=index(json.loads((root/'kb/manifest.json').read_text(encoding='utf8')))
    Path('reports').mkdir(exist_ok=True)
    with open('reports/e2e_baseline.jsonl','w',encoding='utf8') as out:
        for line in (root/'e2e_eval.jsonl').read_text(encoding='utf8').splitlines():
            r=json.loads(line)
            start=time.perf_counter()
            candidates=predict(r['query'],inv,n)
            duration=(time.perf_counter()-start)*1000
            print(json.dumps(dict(r,method='standard_exact_idf',candidates=candidates,
                                  rounds=1,latency_ms=round(duration,5)),ensure_ascii=False),file=out)
if __name__=='__main__':main()
