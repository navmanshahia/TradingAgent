"""Optional deterministic LangGraph research DAG, backed by durable SQL job leases."""
from typing import TypedDict,Annotated
from operator import add
from .agent_queue import AgentQueue
from .providers import ProviderUnavailable

GROUPS={'technical':[1,3,4,5,9,19,20],'evidence':[2,10,11,13,14,15,16,17,18],'risk':[6,7,8,21],'oversight':[22,24,25]}

def run_graph(store,bid):
    try:from langgraph.graph import StateGraph,START,END
    except ImportError:raise ProviderUnavailable('Install requirements-orchestration.txt for LangGraph') from None
    q=AgentQueue(store);q.status(bid)
    class State(TypedDict,total=False):
        bid:str
        validation:bool
        groups:Annotated[list,add]
        result:dict
    def perform(agent):
        for _ in range(3):
            r=q.status(bid);job=r['jobs'][agent-1]
            if job['state'] in ('done','dead') or r['state']=='failed':return job
            if not q.work(bid,agent=agent):return q.status(bid)['jobs'][agent-1]
        return q.status(bid)['jobs'][agent-1]
    def validate_data(state):
        j=perform(23)
        return {'validation':j['state']=='done' and j['result']['status']=='ready'}
    def branch(name):
        def node(state):
            jobs=[perform(i) for i in GROUPS[name]]
            return {'groups':[{'group':name,'roles':[{'agent':j['agent'],'state':j['state']} for j in jobs]}]}
        return node
    def chief(state):
        r=q.status(bid)
        if all(j['state']=='done' for j in r['jobs'] if j['agent']!=12):perform(12)
        return {}
    def report(state):return {'result':q.status(bid)}
    builder=StateGraph(State);builder.add_node('validate_data',validate_data)
    for name in GROUPS:builder.add_node(name,branch(name))
    builder.add_node('chief',chief);builder.add_node('report',report)
    builder.add_edge(START,'validate_data')
    builder.add_conditional_edges('validate_data',lambda s:list(GROUPS) if s['validation'] else ['report'],list(GROUPS)+['report'])
    builder.add_edge(list(GROUPS),'chief')
    builder.add_edge('chief','report');builder.add_edge('report',END)
    result=builder.compile().invoke({'bid':bid,'groups':[]},config={'max_concurrency':4})
    return {'orchestrator':'LangGraph deterministic research DAG','validation':result.get('validation',False),'groups':result.get('groups',[]),'batch':result['result'],'authorization':False,'paid_api_cost_usd':0}
