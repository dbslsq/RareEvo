"""Check dataset alignment and measure sensitivity to removing symptoms."""
import json,re,hashlib,sys
from pathlib import Path
from standard_baseline import index,predict

def read(path):
    return [json.loads(l) for l in Path(path).read_text(encoding='utf8').splitlines()]
def main():
    base=Path('data/processed')
    m=json.loads((base/'kb/manifest.json').read_text(encoding='utf8'))
    inv,n=index(m)
    l1,l2,l3=[read(base/(name+'.jsonl')) for name in ['gold','retrieval_eval','e2e_eval']]
    out={}
    assert len({(r['disease_id'],r['phenotype_id']) for r in l1})==len(l1)
    assert len({r['disease_id'] for r in l1})==150
    assert len({r['gold_disease_id'] for r in l3})==len(l3)
    assert len({r['gold_hpo_ids'][0] for r in l2})==len(l2)
    held={r['gold_disease_id'] for r in l3}
    for group in [l1,l2,l3]:
        assert len({r['sample_id'] for r in group})==len(group)
    for r in l2+l3:
        assert len(r['gold_hpo_ids'])==len(r['gold_passages'])
        for hp,ref in zip(r['gold_hpo_ids'],r['gold_passages']):
            doc=m[ref['doc_id']]
            assert doc['layer']=='standard'
            p=doc['paragraphs'][ref['paragraph_index']]
            assert hp in p and ('ev:HPOA:'+doc['disease_id']+':'+hp) in p
            if 'source_case' in r:
                case=m[r['source_case']]
                assert doc['disease_id']==r['gold_disease_id']
                assert hp in '\n'.join(case['paragraphs'])
                assert case['disease_zh'] not in r['query'] and doc['disease_id'] not in r['query']
                assert not re.search(r'HP:\d+|CN-RD-|OMIM:|ORPHA:|PMID:',r['query'])
            else:
                assert doc['disease_id'] not in held
    for k in (1,2,3,5):
        hits=[]
        for row in l3:
            terms=row['query'].split('主要表现为')[1].split('。')[0].split('、')
            preds=predict('、'.join(terms[:k]),inv,n)
            ids=[x['disease_id'] for x in preds]
            hits.append((row['gold_disease_id'] in ids[:1],row['gold_disease_id'] in ids))
        out[f'up_to_{k}']=dict(top1=sum(h[0] for h in hits),top3=sum(h[1] for h in hits),total=len(hits))
    print(out)
    Path('reports/l3_sensitivity.json').write_text(json.dumps(out,indent=2))
    if '--full' in sys.argv:
        for labels,filename in [(l2,'retrieval_predictions'),(l3,'e2e_baseline')]:
            predictions=read('reports/'+filename+'.jsonl')
            assert len(labels)==len(predictions)
            for row,pred in zip(labels,predictions):
                assert all(pred[k]==v for k,v in row.items())
                refs=pred.get('retrieved',[]) + [e for c in pred['candidates'] for e in c.get('evidence',[])]
                for ref in refs:
                    doc=m[ref['doc_id']]
                    assert 0<=ref['paragraph_index']<len(doc['paragraphs'])
                    if 'hpo_id' in ref:
                        assert doc['layer']=='standard'
                        assert ref['hpo_id'] in doc['paragraphs'][ref['paragraph_index']]
        print('All prediction rows aligned and passage coordinates valid.')
    print('Validated',len(l1),len(l2),len(l3))
if __name__=='__main__':main()
