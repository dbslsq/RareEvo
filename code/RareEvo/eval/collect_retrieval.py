"""Collect real MCP outputs separately from labels. Use two independent sessions."""
import asyncio,json,hashlib,time
from pathlib import Path
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

async def main():
    src=Path('data/processed/retrieval_eval.jsonl')
    rows=[json.loads(l) for l in src.read_text(encoding='utf8').splitlines()]
    folder=Path('reports')
    folder.mkdir(exist_ok=True)
    digest=hashlib.sha256(src.read_bytes()).hexdigest()
    async def collect(port,tool,field):
        log=folder/(tool+'.jsonl')
        results={}
        if log.exists():
            for line in log.read_text(encoding='utf8').splitlines():
                row=json.loads(line)
                if row['dataset']==digest:results[row['sample_id']]=row
        async with streamablehttp_client(f'http://127.0.0.1:{port}/mcp') as (r,w,_):
            async with ClientSession(r,w) as client:
                await client.initialize()
                with log.open('a',encoding='utf8') as out:
                    for row in rows:
                        key=row['sample_id']
                        if key in results:continue
                        args={'text':row['mention'],'top_k':5} if port==8002 else {'query':row['query'],'top_k':5}
                        t=time.monotonic()
                        resp=await client.call_tool(tool,args)
                        if resp.isError:raise RuntimeError(resp.content[0].text[:180])
                        items=json.loads(resp.content[0].text)[field]
                        record=dict(dataset=digest,sample_id=key,latency_ms=round((time.monotonic()-t)*1000,1))
                        record[field]=[{k:v for k,v in item.items() if k in ('hpo_id','doc_id','paragraph_index','evidence_id','score','confidence')} for item in items]
                        print(json.dumps(record,ensure_ascii=False),file=out,flush=True)
                        results[key]=record
        return results
    norm,docs=await asyncio.gather(collect(8002,'normalize_phenotype','candidates'),collect(8003,'retrieve_clauses','passages'))
    with (folder/'retrieval_predictions.jsonl').open('w',encoding='utf8') as f:
        for row in rows:
            k=row['sample_id']
            print(json.dumps(dict(row,candidates=norm[k]['candidates'],retrieved=docs[k]['passages']),ensure_ascii=False),file=f)
if __name__=='__main__':asyncio.run(main())
