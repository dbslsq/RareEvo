"""Synthetic regression checks independent of the benchmark labels."""
import unittest
from mcp_services.guideline_retriever.retriever import HybridRetriever

class Index:
    def __init__(self):
        self.meta=[
            dict(doc_id='s',paragraph_index=2,layer='standard',doc_title='测试甲病（Alpha）',text='| HP:1234567 | 测试症状 | Test finding | 相关 | ORPHA:88 | ev:HPOA:ORPHA:88:HP:1234567 |'),
            dict(doc_id='b',paragraph_index=0,layer='business',doc_title='模拟',text='模拟病例')]
    def search(self,vec,top_k):
        return [dict(self.meta[1], score=0.9),dict(self.meta[0],score=0.1)]

class TestCatalog(unittest.TestCase):
    def setUp(self):
        self.r=HybridRetriever(embed_fn=lambda _: [1], vector_index=Index())
    def test_both_fields(self):
        for query in ['测试症状，考虑测试甲病吗','ORPHA:88 HP:1234567','Alpha test finding']:
            self.assertEqual([p.doc_id for p in self.r.retrieve(query)],['s','b'])
    def test_no_disease(self):
        self.assertEqual(self.r.retrieve('测试症状')[0].doc_id,'b')
    def test_filter(self):
        self.assertEqual(self.r.retrieve('测试甲病 测试症状',['paper']),[])
        self.assertEqual([p.doc_id for p in self.r.retrieve('测试甲病 测试症状',['catalog'])],['s'])
    def test_empty(self):
        self.assertEqual(HybridRetriever().retrieve('症状',['catalog']),[])
if __name__=='__main__':unittest.main()
