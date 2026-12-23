"""离线接口回归测试，仅使用合成示例。"""
import json,subprocess,sys,tempfile,unittest
from pathlib import Path

class Scoring(unittest.TestCase):
    def score(self, layer, rows, ok=True, extra=()):
        with tempfile.TemporaryDirectory() as folder:
            p = Path(folder)
            src, out = p/'input.jsonl', p/'out'
            src.write_text(''.join(json.dumps(row)+'\n' for row in rows),encoding='utf8')
            args = ['--input',src]
            if layer=='ontology':
                gold=p/'gold'
                gold.write_text('{"disease_id":"D","phenotype_id":"H"}',encoding='utf8')
                args=['--pred',src,'--gold',gold]
            proc=subprocess.run([sys.executable,'-X','utf8',Path(__file__).with_name('eval_'+layer+'.py'),*args,'--output',out,*extra],capture_output=True)
            self.assertEqual(proc.returncode==0,ok,proc.stderr)
            self.assertEqual(out.exists(),ok)
            if ok:
                data=out.read_text('utf8')
                return data if layer=='ontology' else json.loads(data)

    def test_graph(self):
        for row in [dict(src='D',dst='H',rel='suggests'),dict(disease_id='D',phenotype_id='H')]:
            self.assertIn('10,1.0,1.0,1.0,1,1',self.score('ontology',[row]))
    def test_separate_rankings(self):
        ref=dict(doc_id='doc',paragraph_index=0)
        r=self.score('retrieval',[dict(gold_hpo_ids=['H'],gold_passages=[ref],retrieved=[ref],candidates=[dict(hpo_id='X'),dict(hpo_id='H')])])
        self.assertEqual((r['mrr'],r['top1_hit_rate'],r['top5_hit_rate'],r['locator_accuracy']),(0.5,0,1,1))
    def test_end(self):
        row=dict(gold_disease_id='D',rounds=1,latency_ms=100,candidates=[dict(disease_id='D',evidence=[dict(doc_id='doc',paragraph_index=0)])])
        r=self.score('e2e',[row,dict(row,candidates=[])])
        self.assertEqual((r['top1_accuracy'],r['evidence_complete_rate']),(0.5,0.5))
        self.score('e2e',[row],False,['--run'])
    def test_missing(self):
        for layer in ('retrieval','ontology','e2e'):
            self.score(layer,[],False)
            self.score(layer,[{}],False)
if __name__=='__main__':
    unittest.main()

