"""Paired rank and latency comparison. No model inputs are constructed here."""
import csv,json,statistics,hashlib
from pathlib import Path

def records(p):
    rows=[json.loads(l) for l in Path(p).read_text(encoding='utf8').splitlines()]
    index={r['sample_id']:r for r in rows}
    assert len(index)==len(rows)
    return index

def coord(p):
    return f"{p['doc_id']}#p{p['paragraph_index']}"

def main():
    src=Path('data/processed/retrieval_eval.jsonl')
    labels=records(src)
    digest=hashlib.sha256(src.read_bytes()).hexdigest()
    sets={'mcp_before':records('reports/before/retrieve_clauses.jsonl'),
          'mcp_after':records('reports/retrieve_clauses.jsonl'),
          'aidp_after':records('reports/aidp_predictions.jsonl')}
    for rows in sets.values():
        assert rows.keys()==labels.keys()
    summary={'dataset_sha256':digest,'queries':len(labels)}
    ranks={}
    for name,rows in sets.items():
        ranks[name]={}
        times=[]
        for k,row in rows.items():
            gold={coord(p) for p in labels[k]['gold_passages']}
            if 'passages' in row:
                assert row['dataset']==digest
                ids=[coord(p) for p in row['passages']]
            else:
                ids=row['ids']
            assert len(ids)<=5
            ranks[name][k]=next((i for i,x in enumerate(ids,1) if x in gold),0)
            times.append(row['latency_ms'])
        rr=list(ranks[name].values())
        summary[name]=dict(hit1=rr.count(1),hit5=sum(bool(r) for r in rr),
                           mrr5=round(sum(1/r for r in rr if r)/len(rr),5),
                           median_ms=round(statistics.median(times),1),mean_ms=round(statistics.mean(times),1))
    with open('reports/paired_ranks.csv','w',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f)
        w.writerow(['sample_id','query','gold_anchor',*sets])
        for k,r in labels.items():
            w.writerow([k,r['query'],coord(r['gold_passages'][0]),*[ranks[n][k] for n in sets]])
    Path('reports/comparison.json').write_text(json.dumps(summary,indent=2))
    print(summary)

if __name__=='__main__':main()

