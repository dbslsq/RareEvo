"""Check a local RareEvo FusionSearch deployment against existing retrieval queries."""
import json,os,time,urllib.request
from pathlib import Path

def main():
    ids=os.environ['RAREEVO_KDS_IDS'].split(',')
    url='http://127.0.0.1:30081/KnowledgeBase/Tenants/aidp/Retrieval/FusionSearch'
    key=os.environ['AIDP_API_KEY']
    rows=[json.loads(s) for s in Path('data/processed/retrieval_eval.jsonl').read_text().splitlines()]
    with open('reports/aidp_predictions.jsonl','w',encoding='utf8') as f:
        for row in rows:
            data=dict(query=row['query'],kds_list=ids,search_method='hybrid_search',
                      reranking_enable=True,top_k=5,multi_modal=False)
            req=urllib.request.Request(url,json.dumps(data).encode(),headers={'Content-Type':'application/json','Authorization':'Bearer '+key})
            t=time.perf_counter()
            with urllib.request.urlopen(req,timeout=90) as res:
                results=json.load(res)['result']
            ms=round((time.perf_counter()-t)*1000,1)
            print(json.dumps(dict(sample_id=row['sample_id'],ids=[x['id'] for x in results],latency_ms=ms)),file=f,flush=True)

if __name__=='__main__':main()
