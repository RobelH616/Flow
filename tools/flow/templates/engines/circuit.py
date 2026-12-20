"""A deliberately small acyclic gate-netlist evaluator."""
def _gate(kind,x):
    if kind=="NOT":return 1-x[0]
    if kind=="AND":return int(all(x))
    if kind=="OR":return int(any(x))
    if kind=="NAND":return 1-int(all(x))
    if kind=="NOR":return 1-int(any(x))
    if kind=="XOR":return sum(x)%2
    raise ValueError(kind)
def evaluate(netlist,inputs):
    wires={k:int(bool(v)) for k,v in inputs.items()}
    for name,kind,args in netlist["gates"]:wires[name]=_gate(kind,[wires[i] for i in args])
    return {o:wires[o] for o in netlist["outputs"]}
def random_netlist(rng,n_inputs,n_gates):
    names=[chr(97+i) for i in range(n_inputs)];gates=[]
    for i in range(n_gates):
        kind=rng.choice(("AND","OR","NAND","NOR","XOR","NOT"));args=rng.sample(names,1 if kind=="NOT" else 2);name=f"g{i+1}";gates.append((name,kind,args));names.append(name)
    return {"gates":gates,"outputs":[names[-1]]}
def render(netlist):return "\n".join(f"- {n} = {k}({', '.join(a)})" for n,k,a in netlist["gates"])
def self_test():
    n={"gates":[("g1","NAND",["a","b"]),("out","XOR",["g1","c"])],"outputs":["out"]};assert evaluate(n,{"a":1,"b":1,"c":0})=={"out":0} and "g1 = NAND(a, b)" in render(n)
