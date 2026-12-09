"""Offline AST metrics, explicitly not Ruff, Radon or a type checker."""
import argparse, ast, hashlib, json, tempfile, zipfile
from pathlib import Path
from verify_optimizer_equivalence import EXPECTED

class Complexity(ast.NodeVisitor):
    def __init__(self): self.score=1
    def visit_FunctionDef(self,node): pass
    visit_AsyncFunctionDef=visit_FunctionDef
    visit_ClassDef=visit_FunctionDef
    def generic_visit(self,node):
        if isinstance(node,(ast.If,ast.IfExp,ast.For,ast.AsyncFor,ast.While,ast.ExceptHandler,ast.Assert)): self.score+=1
        elif isinstance(node,ast.BoolOp): self.score+=len(node.values)-1
        elif isinstance(node,ast.comprehension): self.score+=1+len(node.ifs)
        super().generic_visit(node)

def metrics(root):
    out={}
    for file in sorted(root.glob('*.py')):
        text=file.read_text(); tree=ast.parse(text); funcs=[]
        for n in ast.walk(tree):
            if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)):
                v=Complexity()
                for stmt in n.body: v.visit(stmt)
                funcs.append({'name':n.name,'line':n.lineno,'span':n.end_lineno-n.lineno+1,'decision_score':v.score})
        out[file.name]={'lines':len(text.splitlines()),'functions':len(funcs),'max_span':max((f['span'] for f in funcs),default=0),'max_decision_score':max((f['decision_score'] for f in funcs),default=0),'detail':funcs}
    return out

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--archive',type=Path,required=True);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    assert hashlib.sha256(a.archive.read_bytes()).hexdigest()==EXPECTED
    with tempfile.TemporaryDirectory() as t:
        with zipfile.ZipFile(a.archive) as z:z.extractall(t)
        out={'method':'AST decision proxy: 1 + if/if-expression/loop/except/assert + extra Boolean operands + comprehension generators/filters; nested function/class bodies excluded from parent. Physical span includes docstrings/comments. Not Radon CC or MI.','baseline':metrics(Path(t)/'prompt-wats-main/src/medsupply'),'astra':metrics(Path(__file__).resolve().parents[1]/'src/medsupply')}
    a.output.write_text(json.dumps(out,indent=2)+'\n')
    for n in ['multiperiod.py','domain.py','api.py','service.py']:
        print(n,*[(out[v][n]['max_span'],out[v][n]['max_decision_score']) for v in ['baseline','astra']])
if __name__=='__main__':main()
