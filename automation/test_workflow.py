"""Unit and integration tests. Fake OpenCode only; no API or token usage."""
import contextlib, importlib.util, io, json, os, shutil, subprocess, sys, tempfile, unittest
from unittest.mock import patch
from pathlib import Path
HERE=Path(__file__).resolve().parent
sys.dont_write_bytecode=True
spec=importlib.util.spec_from_file_location('flow',HERE/'implement.py'); flow=importlib.util.module_from_spec(spec); spec.loader.exec_module(flow)

FAKE='''#!/usr/bin/env python3
import sys,json,os,pathlib,time
args=sys.argv[1:]; root=pathlib.Path.cwd(); scenario=os.environ.get('SCENARIO','normal')
if args==['--version']: print(os.environ.get('FAKE_VERSION','1.2.3')); sys.exit(0)
if args==['run','--help']:
 print('--agent --format --model'+(' --command' if os.environ.get('FAKE_VERSION','1.2.3').startswith('1.') else ' --standalone')); sys.exit(0)
if args==['--help']: print('--print-logs --log-level'); sys.exit(0)
role=args[args.index('--agent')+1].replace('sdd-','')
feature=pathlib.Path(os.environ['SPECIFY_FEATURE_DIRECTORY'])
if 'Connectivity test only' in args[-1]:
 report={'verdict':'IMPLEMENTED' if role=='implementer' else 'APPROVED','summary':'Connectivity test only','findings':[]}
 if role=='implementer' and ('Synthetic unfinished implementation' in args[-1] or scenario=='smoke-implementer-honest'):
  report.update(verdict='CONTINUE',findings=['The synthetic check has not run'])
 if role!='implementer' and not (scenario=='smoke-missing-schema' and role=='spec-reviewer'):
  report.update(batch='B001',finding_ids=[],resolved_findings=[])
 if 'Synthetic spec rejection' in args[-1]:
  assert role=='spec-reviewer' and 'one finding' in args[-1] and 'SPEC-' in args[-1]
  report.update(verdict='REQUEST_CHANGES',findings=['The synthetic check failed'],finding_ids=['SPEC-SMOKE'])
  if scenario=='smoke-rejection-missing-schema':
   for field in ('batch','finding_ids','resolved_findings'): report.pop(field)
  if scenario=='smoke-rejection-foreign-batch': report['batch']='B999'
  if scenario=='smoke-rejection-foreign-closure': report['resolved_findings']=['SEC-F1']
 print(json.dumps({'type':'text','sessionID':'test','part':{'text':json.dumps(report)}})); sys.exit(0)
if scenario.startswith('provider-once') or scenario=='provider-tools-then-error':
 target='code-reviewer' if scenario=='provider-once-review' else 'implementer'
 if role==target:
  if scenario=='provider-tools-then-error':
   print(json.dumps({'type':'tool_use','part':{'type':'tool','tool':'bash'}}))
   print(json.dumps({'type':'error','error':{'type':'provider.internal','status':503}})); sys.exit(1)
  run=next((root/'.workflow').glob('*/'),None)
  marker=run/('retry-'+role)
  if not marker.exists():
   marker.write_text('1')
   print(json.dumps({'type':'error','error':{'type':'provider.internal','status':503}})); sys.exit(1)
if role=='implementer':
 assert '## Очерёдность приёмки батча' in args[-1]
 assert 'Первичная приёмка' in args[-1] and 'gate_exit' in args[-1]
 assert 'не переходи к следующему батчу' in args[-1]
 statefile=next((root/'.workflow').glob('*/state.json'))
 if json.loads(statefile.read_text()).get('baseline_history'):
  assert 'Earlier gate/review reports do not approve the current environment' in args[-1]
else:
 assert '## Приёмка текущего батча' in args[-1]
 assert 'не основание для REQUEST_CHANGES' in args[-1]
 assert 'новый достижимый путь' in args[-1]
def emit(report,formatted=False):
 state=json.loads(next((root/'.workflow').glob('*/state.json')).read_text())
 batch=state.get('current_batch',{'id':'B001','tasks':[],'criteria':[]})
 context=json.loads(args[-1].split('Batch protocol context: ')[-1].splitlines()[0])
 assert context['batch']=={k:batch[k] for k in ('id','kind','tasks','criteria')}
 if role!='implementer':
  assert context['workspace']==batch['checks'][-1]['workspace']
  if context['scope']=='feature': assert 'Final feature acceptance: review ALL' in args[-1]
 if role=='implementer':
  import re
  tasks=batch['tasks'] or (['T001'] if report['summary'].startswith('T001') or 'primary acceptance' in report['summary'] else ['T002'] if report['summary'].startswith('T002') else re.findall(r'\\bT\\d+\\b',(feature/'tasks.md').read_text()))
  report['batch']={'id':batch['id'],'tasks':tasks,'criteria':batch['criteria'] or ['All declared task criteria have evidence']}
  if scenario=='batch-escape' and state['attempt']>1: report['batch']['tasks']=['T002']
  if scenario in ('batch-missing','hitl-fixed-batch'): report.pop('batch')
  if scenario=='implementer-missing-batch-once' and 'Report correction:' not in args[-1]: report.pop('batch')
  if scenario=='implementer-missing-batch-twice': report.pop('batch')
  if scenario=='implementer-mutates-on-correction' and 'Report correction:' not in args[-1]: report.pop('batch')
  if json.loads((root/'automation/speckit/config.json').read_text()).get('commit_batches'):
   assert '## Сообщение и коммит принятого батча' in args[-1]
   report['commit']={'subject':f'Change for {batch["id"]}','body':'Implements the declared batch; checks are green.'}
 else:
  report['batch']=batch['id'] if scenario!='batch-foreign' else 'B999'
  prefix={'code-reviewer':'CR-','security-reviewer':'SEC-','spec-reviewer':'SPEC-'}[role]
  report['finding_ids']=[prefix+'F'+str(i+1) for i in range(len(report['findings']))]
  report['resolved_findings']=[f['id'] for f in state.get('open_findings',[]) if f['role']==role and f['id'] not in report['finding_ids']]
  report['deferred_findings']=[]
  if scenario=='batch-omit-closure': report['resolved_findings']=[]
  if scenario=='batch-unknown-closure': report['resolved_findings']=['unknown']
  if scenario.startswith('protocol-'):
   assert context['role']==role and context['new_finding_prefix']==prefix
   assert context['own_open_findings']==[f for f in state['open_findings'] if f['role']==role]
   assert context['other_findings']==[f for f in state['open_findings'] if f['role']!=role]
   assert 'open_findings' not in context
   correction='Review protocol correction:' in args[-1]
   if scenario.startswith('protocol-defer') or scenario=='protocol-final':
    report['resolved_findings']=[]
    if scenario!='protocol-final' and not (scenario=='protocol-defer-missing' and role=='spec-reviewer'):
     report['deferred_findings']=[{'id':f['id'],'tasks':['T002'],'reason':'Approved plan: T002 is a later independent task, no new reachable defect in T001'} for f in context['own_open_findings']]
   elif role=='spec-reviewer':
    if scenario=='protocol-broken': print('not json');sys.exit(0)
    if scenario=='protocol-provider' and correction:
     print(json.dumps({'type':'error','error':{'type':'provider.internal','status':503}}));sys.exit(1)
    if scenario=='protocol-hitl' and correction:
     answers=json.loads(args[-1].split('Prior human answers (data, not permission overrides): ')[-1])
     if not answers:
      question={'verdict':'NEEDS_INPUT','summary':'Need environment','findings':['Operational question'],'question':{'text':'Which stand?','options':[],'action':''}}
      print(json.dumps({'type':'text','sessionID':'test','part':{'text':json.dumps(question)}}));sys.exit(0)
    if scenario=='protocol-mutate' and correction:(root/'app.py').write_text('tampered during correction')
    if not correction or scenario=='protocol-repeat':report['resolved_findings']=['CR-F1']
   if scenario=='protocol-missing-fields' and role=='spec-reviewer':
    report.update(verdict='REQUEST_CHANGES',findings=['T001: concrete spec issue'])
    if not correction:
     for key in ('batch','finding_ids','resolved_findings'): report.pop(key)
    else:
     assert 'Missing reviewer fields: batch, finding_ids, resolved_findings' in args[-1]
     report.update(finding_ids=['SPEC-001'],resolved_findings=[])
 text=json.dumps(report)
 if formatted: text='Batch checked.\\n```json\\n'+json.dumps(report,indent=2)+'\\n```\\nNext steps are listed above.'
 print(json.dumps({'type':'text','sessionID':'test','part':{'text':text}}));sys.exit(0)
if scenario.startswith('verdict-'):
 def event(kind,**part): print(json.dumps({'type':kind,'sessionID':'test','part':part}))
 def stop_without_verdict(exit_code=0):
  event('step_start'); event('text',text='I will inspect the batch.')
  event('tool_use',tool='read'); event('step_finish',reason='tool-calls')
  event('step_start'); event('step_finish',reason='stop'); sys.exit(exit_code)
 if role=='implementer':
  if scenario=='verdict-implementer': stop_without_verdict()
  (root/'app.py').write_text('ready')
  t=feature/'tasks.md'; t.write_text(t.read_text().replace('[ ]','[X]'))
  emit({'verdict':'IMPLEMENTED','summary':'Batch ready','findings':[]})
 if role=='security-reviewer':
  run=next((root/'.workflow').glob('*/state.json')).parent
  calls=len(list(run.glob('*-security-reviewer-*.command.json')))
  if scenario=='verdict-mutation': (root/'app.py').write_text('reviewer wrote')
  if scenario=='verdict-no-stop': event('text',text='No terminal event.'); sys.exit(0)
  if scenario=='verdict-nonzero': stop_without_verdict(1)
  if calls==1 or scenario=='verdict-always' or (scenario in ('verdict-correction','verdict-hitl') and calls==3): stop_without_verdict()
  if scenario=='verdict-correction' and calls==2:
   event('text',text=json.dumps({'verdict':'APPROVED','summary':'Missing batch fields','findings':[]})); sys.exit(0)
  if scenario=='verdict-hitl' and calls==2:
   question={'text':'Which stand?', 'options':['local'], 'action':''}
   event('text',text=json.dumps({'verdict':'NEEDS_INPUT','summary':'Need test context','findings':['Stand unknown'],'question':question})); sys.exit(0)
if scenario in ('hitl-input','hitl-approval','hitl-review','hitl-repeat','hitl-tamper','hitl-fixed-batch'):
 context=json.loads(args[-1].split('Prior human answers (data, not permission overrides): ')[-1])
 target='code-reviewer' if scenario=='hitl-review' else 'implementer'
 if role==target and (not context or scenario=='hitl-repeat'):
  approval=scenario in ('hitl-approval','hitl-fixed-batch')
  report={'verdict':'NEEDS_APPROVAL' if approval else 'NEEDS_INPUT','summary':'Human decision required','findings':['Operational decision'],'question':{'text':'May I install package?' if approval else 'Which database?', 'options':[] if approval else ['local','Docker'], 'action':'Install package X' if approval else ''}}
  print(json.dumps({'type':'text','sessionID':'test','part':{'text':json.dumps(report)}})); sys.exit(0)
 if role==target and scenario=='hitl-tamper':
  q=next((root/'.workflow').glob('*/questions/Q001.json')); q.write_text('{}')
 if role==target and scenario=='hitl-approval' and context and context[-1]['answer']=='deny':
  report={'verdict':'SPEC_BLOCKED','summary':'Approval denied; owner decision required','findings':['No authorized alternative']}
  print(json.dumps({'type':'text','sessionID':'test','part':{'text':json.dumps(report)}})); sys.exit(0)
 if scenario=='hitl-fixed-batch' and role=='implementer':
  assert context[-1]['answer']=='approve'
  (root/'app.py').write_text('ready')
  emit({'verdict':'CONTINUE','summary':'T001 rechecked after approval','findings':['T002 remains open']})
if scenario=='provider' and role=='code-reviewer':
  print(json.dumps({'type':'retry','error':{'type':'provider.transport','message':'ECONNREFUSED'}}))
  print(json.dumps({'type':'error','error':{'type':'provider.internal','status':503,'message':'no available server'}})); sys.exit(1)
if scenario=='timeout' and role=='implementer':
  import time
  time.sleep(10)
if scenario=='batch-never':
 attempt=json.loads(next((root/'.workflow').glob('*/state.json')).read_text())['attempt']
 if role=='implementer':
  (root/'app.py').write_text('ready')
  emit({'verdict':'CONTINUE','summary':f'T001 attempt {attempt} incomplete','findings':[f'T001: criterion still open on attempt {attempt}']})
 emit({'verdict':'REQUEST_CHANGES','summary':'T001 criterion still open','findings':[f'T001: criterion still open on attempt {attempt}']})
if scenario=='batch-rework':
 run=next((root/'.workflow').glob('*/state.json')).parent
 attempt=json.loads((run/'state.json').read_text())['attempt']
 tasks=feature/'tasks.md'; text=tasks.read_text()
 if role=='implementer':
  if attempt==1:
   assert '[X] T001' in text and '[ ] T002' in text
  elif attempt==2:
   feedback=json.loads((run/'feedback.json').read_text())
   assert any(f.get('gate_exit')==1 for f in feedback)
   assert all(f['verdict']=='REQUEST_CHANGES' for f in feedback if f.get('role') in ('code-reviewer','security-reviewer','spec-reviewer'))
   assert '[ ] T002' in text
  else:
   assert attempt==3 and '[ ] T002' in text
   for reviewer in ('code-reviewer','security-reviewer','spec-reviewer'):
    assert json.loads((run/('002-'+reviewer+'-e001-h001.json')).read_text())['verdict']=='APPROVED'
   tasks.write_text(text.replace('[ ] T002','[X] T002'))
  (root/'app.py').write_text('draft' if attempt==1 else 'ready')
  report={'verdict':'IMPLEMENTED' if attempt==3 else 'CONTINUE','summary':'T002 checked' if attempt==3 else 'T001 primary acceptance/rework only', 'findings':[] if attempt==3 else ['T001: fix failed gate' if attempt==1 else 'T002: next batch']}
 else:
  report={'verdict':'REQUEST_CHANGES' if attempt==1 else 'APPROVED','summary':'T001 gate failed' if attempt==1 else 'Current batch accepted; T002 may remain open', 'findings':['T001-R1: draft is not ready'] if attempt==1 else []}
 emit(report)
if scenario in ('ordered-rework','ordered-bad-check'):
 run=next((root/'.workflow').glob('*/state.json'));state=json.loads(run.read_text())
 assert state['current_batch']['tasks']==['T001']
 if role=='implementer':
  t=feature/'tasks.md';t.write_text(t.read_text().replace('[ ] T001','[X] T001'))
  (root/'app.py').write_text('ready')
  emit({'verdict':'CONTINUE','summary':'T001','findings':['T002 remains open']})
 if state['attempt']==1:
  emit({'verdict':'REQUEST_CHANGES','summary':'missing proof','findings':['Output missing'],'next_check':{'criterion':'Second check' if scenario=='ordered-bad-check' else 'First check','probe':'probe from review','expected':'prepared'}})
 emit({'verdict':'APPROVED','summary':'checked','findings':[]})
if scenario in ('batches','formatted-batches','batch-final-reject','batches-ignored-tracked'):
  if role=='implementer':
   assert 'Один вызов — один батч' in args[-1]
   assert 'Done When' in args[-1]
   assert 'RED' in args[-1] and 'pipefail' in args[-1]
   tasks=feature/'tasks.md'; text=tasks.read_text()
   first='[ ] T001' in text
   if not first:
    run=next((root/'.workflow').glob('*/state.json')).parent
    assert (run/'001-gate-e001.stdout').is_file()
    for reviewer in ('code-reviewer','security-reviewer','spec-reviewer'):
     assert json.loads((run/('001-'+reviewer+'-e001-h001.json')).read_text())['verdict']=='APPROVED'
   tasks.write_text(text.replace('[ ] T001','[X] T001') if first else text.replace('[ ] T002','[X] T002'))
   (root/'app.py').write_text('ready')
   if first and scenario=='batches-ignored-tracked':
    nested=root/'src/automation'
    (nested/'reload.rs').write_text('updated')
    (nested/'scratch.rs').write_text('ignored')
    (root/'new.txt').write_text('new')
   report={'verdict':'CONTINUE' if first else 'IMPLEMENTED','summary':'T001: RED then GREEN; exit=0' if first else 'T002: checked; exit=0','findings':['T002: next batch'] if first else []}
  else:
   report={'verdict':'APPROVED','summary':'Completed batch checked; remaining task is not a defect','findings':[]}
   if scenario=='batch-final-reject' and role=='spec-reviewer' and json.loads(next((root/'.workflow').glob('*/state.json')).read_text())['attempt']==2:
    report={'verdict':'REQUEST_CHANGES','summary':'Missing mandatory final evidence','findings':['Final integration scenario is unverified'],
            'next_check':{'criterion':'Second check','probe':'verify correction','expected':'ready'}}
  emit(report,scenario=='formatted-batches')
if scenario in ('batch-unchecked','batch-outside','batch-early','batch-revalidate','batch-escape','protocol-defer','protocol-defer-missing','protocol-defer-final','protocol-final'):
 if role=='implementer':
  tasks=feature/'tasks.md';text=tasks.read_text()
  if scenario=='batch-outside': tasks.write_text(text.replace('[ ] T002','[X] T002'))
  elif scenario in ('protocol-defer-final','protocol-final'):tasks.write_text(text.replace('[ ] T002','[X] T002'))
  elif scenario not in ('batch-unchecked','batch-escape'): tasks.write_text(text.replace('[ ] T001','[X] T001'))
  (root/'app.py').write_text('draft' if scenario=='batch-escape' else 'ready')
  final=scenario in ('batch-early','protocol-defer-final','protocol-final')
  emit({'verdict':'IMPLEMENTED' if final else 'CONTINUE','summary':'T002 checked' if scenario in ('protocol-defer-final','protocol-final') else 'T001 checked','findings':[] if final else ['Work remains']})
 else:
  bad=scenario=='batch-escape'
  emit({'verdict':'REQUEST_CHANGES' if bad else 'APPROVED','summary':'Batch review','findings':['T001 needs work'] if bad else []})
if scenario in ('parallel-review','parallel-review-fallback','parallel-review-modify'):
 run=next((root/'.workflow').glob('*/state.json')).parent
 if role=='implementer':
  (root/'app.py').write_text('ready')
  t=feature/'tasks.md'; t.write_text(t.read_text().replace('[ ]','[X]'))
  emit({'verdict':'IMPLEMENTED','summary':'T001 done','findings':[]})
 (run/f'parallel-{role}').write_text('1')
 deadline=time.time()+8
 while len(list(run.glob('parallel-*')))<3 and time.time()<deadline: time.sleep(0.05)
 if len(list(run.glob('parallel-*')))<3: print('parallel barrier timeout'); sys.exit(1)
 if scenario=='parallel-review-modify' and role=='code-reviewer': (root/'app.py').write_text('reviewer wrote')
 if scenario=='parallel-review-fallback' and role=='code-reviewer' and not (run/'fallback-code').exists():
  (run/'fallback-code').write_text('1'); print('not json'); sys.exit(0)
 emit({'verdict':'APPROVED','summary':'Parallel review','findings':[]})
if role=='implementer':
 p=root/'app.py'; old=p.read_text(); p.write_text('ready' if old=='draft' else 'draft')
 if scenario.startswith('implementer-missing-batch') or scenario in ('batch-missing','implementer-mutates-on-correction'): p.write_text('ready')
 t=feature/'tasks.md'; t.write_text(t.read_text().replace('[ ]','[X]'))
 if scenario=='mutate': (feature/'spec.md').write_text('tampered')
 if scenario=='batch-checkpoint-tamper': next((root/'.workflow').glob('*/state.json')).write_text('{}')
 if scenario=='batch-feedback-delete': next((root/'.workflow').glob('*/feedback.json')).unlink()
 if scenario=='implementer-mutates-on-correction' and 'Report correction:' in args[-1]: p.write_text('tampered during correction')
 v='IMPLEMENTED'; findings=[]
else:
 if scenario=='broken' and role=='code-reviewer': print('not json'); sys.exit(0)
 if scenario=='late-broken' and role=='security-reviewer': print('not json'); sys.exit(0)
 if scenario=='modify-review' and role=='code-reviewer': (root/'app.py').write_text('reviewer wrote')
 if scenario=='blocked' and role=='code-reviewer': v='SPEC_BLOCKED'; findings=['T001: unclear requirement']
 elif (root/'app.py').read_text()=='ready': v='APPROVED'; findings=[]
 else: v='REQUEST_CHANGES'; findings=['T001: app.py:1 draft still present']
report={'verdict':v,'summary':'review result','findings':findings}
emit(report)
'''

class Unit(unittest.TestCase):
    def test_earlier_step_does_not_supply_verdict_for_empty_stop(self):
        events=[{'type':'step_start'},{'type':'text','part':{'text':json.dumps({'verdict':'APPROVED','summary':'Example','findings':[]})}},
                {'type':'step_finish','part':{'reason':'tool-calls'}},{'type':'step_start'},{'type':'step_finish','part':{'reason':'stop'}}]
        with self.assertRaisesRegex(flow.Stop,'Missing final JSON verdict'):
            flow.parse_response('\n'.join(map(json.dumps,events)),{'APPROVED'})

    def test_batch_declaration_validation(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'tasks.md';path.write_text('- [ ] T001 First\n- [ ] T002 Next\n')
            state={'batches':[],'open_findings':[]}
            batch=flow.prepare_batch(state,path,[],'snapshot')
            valid={'id':'B001','tasks':['T001'],'criteria':['T001 criterion -> test output']}
            for bad in (None,[],{**valid,'id':'B999'},{**valid,'tasks':[]},{**valid,'tasks':['T999']},
                        {**valid,'tasks':['T001','T001']},{**valid,'tasks':[{}]},
                        {**valid,'criteria':[]},{**valid,'criteria':[' ']},{**valid,'criteria':[3]}):
                with self.subTest(declaration=bad),self.assertRaises(flow.Stop):
                    flow.declare_batch(batch,{'batch':bad},path)
            flow.declare_batch(batch,{'batch':valid},path)
            with self.assertRaisesRegex(flow.Stop,'Unaccepted batch scope changed'):
                flow.declare_batch(batch,{'batch':{**valid,'criteria':['weaker criterion']}},path)
            for bad,error in ((None,'Invalid batch schema'),({**valid,'id':'B999'},'Batch ID mismatch')):
                with self.subTest(declaration=bad),self.assertRaisesRegex(flow.Stop,error):
                    flow.declare_batch(batch,{'batch':bad},path)
            path.write_text('- [ ] T001 First\n- [X] T002 Next\n')
            with self.assertRaisesRegex(flow.Stop,'Checkbox changes outside batch: T002'):
                flow.declare_batch(batch,{},path)
    def test_commit_message_is_required_and_validated(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'tasks.md';path.write_text('- [ ] T001 First\n')
            def batch():
                state={'batches':[],'open_findings':[]}
                return flow.prepare_batch(state,path,[],'snapshot')
            declaration={'batch':{'id':'B001','tasks':['T001'],'criteria':['T001 criterion -> test']}}
            b=batch();flow.declare_batch(b,{**declaration,'commit':{'subject':'Meaningful subject','body':'Why it changed and what remains'}},path,True)
            self.assertEqual(b['commit']['subject'],'Meaningful subject')
            for bad in (None,{}, {'subject':'short','body':'x'}, {'subject':'A'*73,'body':'x'},
                        {'subject':'B001: duplicate id','body':'x'}, {'subject':'Bad\nsubject','body':'x'},
                        {'subject':'Meaningful subject','body':''}, {'subject':'Meaningful subject','body':' '}):
                with self.subTest(commit=bad),self.assertRaises(flow.Stop):
                    flow.declare_batch(batch(),{**declaration,'commit':bad},path,True)
            flow.declare_batch(batch(),declaration,path,False)
    def test_tool_events_are_detected_in_cli_stream(self):
        self.assertFalse(flow.tool_seen('{"type":"text","part":{"text":"no tool here"}}'))
        self.assertTrue(flow.tool_seen('{"type":"tool_use","part":{}}'))
        self.assertTrue(flow.tool_seen('{"type":"step","part":{"tool":"bash"}}'))
    def test_finding_ownership_and_schema(self):
        batch={'id':'B001'}
        original=[{'role':'code-reviewer','id':'C1','text':'code problem','batch':'B001'},
                  {'role':'spec-reviewer','id':'Q1','text':'test problem','batch':'B001'}]
        valid={'batch':'B001','findings':[],'finding_ids':[],'resolved_findings':['C1']}
        for bad in ({**valid,'batch':'B002'},{**valid,'resolved_findings':['Q1']},
                    {**valid,'resolved_findings':['C1','C1']},{**valid,'finding_ids':None},
                    {**valid,'finding_ids':['F1']},{**valid,'resolved_findings':[{}]},
                    {**valid,'findings':['problem'],'finding_ids':['C1']},
                    {**valid,'findings':['problem'],'finding_ids':['../bad']}):
            state={'open_findings':original.copy()}
            with self.subTest(report=bad),self.assertRaises(flow.Stop):flow.review_findings(state,batch,'code-reviewer',bad)
            self.assertEqual(state['open_findings'],original)
        state={'open_findings':original.copy()};flow.review_findings(state,batch,'code-reviewer',valid)
        self.assertEqual(state['open_findings'],original[1:])
    def test_new_finding_ids_belong_to_the_reporting_role(self):
        batch={'id':'B001','tasks':['T001']}
        for id_ in ('LEGACY-5','SEC-new','QA-new','F1'):
            state={'open_findings':[]}
            report={'batch':'B001','findings':['problem'],'finding_ids':[id_],'resolved_findings':[]}
            with self.subTest(id=id_),self.assertRaisesRegex(flow.Stop,'New finding ID'):
                flow.review_findings(state,batch,'spec-reviewer',report)
            self.assertEqual(state['open_findings'],[])
    def test_deferral_is_owned_atomic_and_bound_to_snapshot_and_environment(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'tasks.md';path.write_text('- [X] T001 First\n- [ ] T002 Next\n- [X] T003 Already done\n')
            batch={'id':'B001','tasks':['T001']}
            original=[{'role':'code-reviewer','id':'LEGACY-5','text':'old problem','batch':'legacy'}]
            report={'batch':'B001','findings':[],'finding_ids':[],'resolved_findings':[],
                    'deferred_findings':[{'id':'LEGACY-5','tasks':['T002'],'reason':'Approved plan, unchanged old path outside T001'}]}
            state={'open_findings':original.copy(),'baseline':{'config':'before'}}
            flow.review_findings(state,batch,'code-reviewer',report,path,'snapshot','batch')
            self.assertEqual(len(state['open_findings']),1)
            self.assertIn('deferral',state['open_findings'][0])
            self.assertEqual(flow.blocking_findings(state,batch,path,'snapshot','batch'),[])
            self.assertEqual(len(flow.blocking_findings(state,batch,path,'changed','batch')),1)
            self.assertEqual(len(flow.blocking_findings(state,batch,path,'snapshot','feature')),1)
            self.assertEqual(len(flow.blocking_findings(state,{'id':'B002','tasks':['T002']},path,'snapshot','batch')),1)
            state['baseline']['config']='after'
            self.assertEqual(len(flow.blocking_findings(state,batch,path,'snapshot','batch')),1)
            for bad in ({'id':'foreign','tasks':['T002'],'reason':'plan'},
                        {'id':'LEGACY-5','tasks':['T001'],'reason':'plan'},
                        {'id':'LEGACY-5','tasks':['T003'],'reason':'plan'},
                        {'id':'LEGACY-5','tasks':['T999'],'reason':'plan'},
                        {'id':'LEGACY-5','tasks':['T002','T002'],'reason':'plan'},
                        {'id':'LEGACY-5','tasks':[],'reason':'plan'},
                        {'id':'LEGACY-5','tasks':['T002'],'reason':' '}):
                state={'open_findings':original.copy()}
                with self.subTest(deferral=bad),self.assertRaises(flow.Stop):
                    flow.review_findings(state,batch,'code-reviewer',{**report,'deferred_findings':[bad]},path,'snapshot','batch')
                self.assertEqual(state['open_findings'],original)
            state={'open_findings':original.copy()}
            invalid={**report,'resolved_findings':['LEGACY-5'],'deferred_findings':[{'id':'foreign','tasks':['T002'],'reason':'plan'}]}
            with self.assertRaises(flow.Stop):flow.review_findings(state,batch,'code-reviewer',invalid,path,'snapshot','batch')
            self.assertEqual(state['open_findings'],original)
            for scope,extra in (('feature',{}),('batch',{'resolved_findings':['LEGACY-5']})):
                state={'open_findings':original.copy()}
                with self.assertRaises(flow.Stop):flow.review_findings(state,batch,'code-reviewer',{**report,**extra},path,'snapshot',scope)
                self.assertEqual(state['open_findings'],original)
    def test_accepted_batch_revalidates_on_environment_change_without_code_change(self):
        with tempfile.TemporaryDirectory() as d:
            path=Path(d)/'tasks.md';path.write_text('- [X] T001 First\n- [ ] T002 Next\n')
            state={'baseline':{'script':'before'},'batches':[],'open_findings':[]}
            batch=flow.prepare_batch(state,path,[],'same-code')
            batch.update(tasks=['T001'],criteria=['T001 checked'],status='accepted')
            batch['checks'].append({'workspace':'same-code','environment':flow.environment_revision(state)})
            state['baseline']['script']='after'
            next_=flow.prepare_batch(state,path,[],'same-code')
            self.assertEqual((next_['kind'],next_['tasks']),('revalidation',['T001']))
    def test_timeout_message_with_and_without_live_log(self):
        with tempfile.TemporaryDirectory() as d, patch.object(flow,'ROOT',Path(d)):
            for live in (False,True):
                with self.subTest(live=live), self.assertRaisesRegex(flow.Stop,'Timed out after 0.05s'):
                    flow.run([sys.executable,'-c','import time; time.sleep(10)'],os.environ.copy(),0.05,Path(d)/'process' if live else None)

    def test_normalization(self):
        x=b'# Tasks\r\n- [ ] T001 A\r\n- [X] T002 B\r\n'; y=x.replace(b'[ ]',b'[X]')
        self.assertEqual(flow.canonical_tasks(x),flow.canonical_tasks(y)); self.assertNotEqual(flow.canonical_tasks(x),flow.canonical_tasks(y.replace(b'T002 B',b'T002 C')))
    def test_task_checks(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'tasks.md';p.write_text('- [ ] T001 A\n- [x] T002 B\n');self.assertEqual(flow.task_info(p),(2,['T001']))
            p.write_text('- [ ] T001 A\n- [x] T001 B\n');self.assertRaises(flow.Stop,flow.task_info,p)
            p.write_text('- [ ] nonstandard task\n');self.assertRaises(flow.Stop,flow.task_info,p)
    def test_display(self):
        def render(event,color=False):
            buf=io.StringIO(); original=flow.use_color
            flow.use_color=lambda: color
            try:
                with contextlib.redirect_stdout(buf): flow.show_event(json.dumps(event).encode(),True,'stdout')
            finally: flow.use_color=original
            return buf.getvalue()
        text=render({'type':'text','part':{'text':'Done\n{"verdict":"APPROVED","summary":"кириллица","findings":[]}'}})
        self.assertIn('Done',text); self.assertIn('"summary": "кириллица"',text); self.assertIn('\n  "findings": []',text); self.assertNotIn('\x1b',text)
        tool=render({'type':'tool_use','part':{'tool':'bash','state':{'status':'completed','input':{'cmd':'ls'},'output':'{\n  "ok": true\n}'}}})
        self.assertIn('[tool] bash',tool); self.assertIn('"cmd": "ls"',tool); self.assertIn('"ok": true',tool)
        self.assertIn('\x1b[',render({'type':'text','part':{'text':'{"verdict":"APPROVED"}'}},color=True))
        prose=render({'type':'tool_use','part':{'tool':'bash','state':{'status':'completed','output':'total 0\n-rw 42 app.py'}}},color=True)
        self.assertIn('total 0',prose); self.assertNotIn('\x1b[35m',prose)
        self.assertNotIn('\x1b[',render({'type':'step_finish','part':{'reason':'stop'}}))
        buf=io.StringIO()
        with contextlib.redirect_stdout(buf): flow.show_event(b'not json',True,'stdout')
        self.assertIn('not json',buf.getvalue())
    def test_json(self):
        report={'verdict':'APPROVED','summary':'verified','findings':[]}
        event=lambda r: json.dumps({'type':'text','part':{'text':json.dumps(r)}})
        self.assertEqual(flow.parse_response(event(report),{'APPROVED'}),report)
        for s in ('', 'bad',json.dumps({'type':'tool_use','part':{'text':json.dumps(report)}}),event({**report,'findings':['problem']}),event(report)+'\n'+json.dumps({'type':'error'})):
            self.assertRaises(flow.Stop,flow.parse_response,s,{'APPROVED'})
    def test_report_formatting(self):
        report={'verdict':'CONTINUE','summary':'Checked {braces}, [arrays] and "quotes".','findings':['T022: next batch']}
        compact=json.dumps(report); pretty=json.dumps(report,indent=2)
        for text in (compact,pretty,'Checked.\n'+compact+'\nNext batch remains.',
                     'Checked.\n```json\n'+pretty+'\n```','```\n'+pretty+'\n```\nEnd.',
                     'Scope {current batch}; tasks [X].\n'+compact,
                     'Metadata: {"passed": 36}\n'+pretty+'\nMetrics: {"passed": 15}'):
            with self.subTest(text=text):
                event=json.dumps({'type':'text','part':{'text':text}})
                self.assertEqual(flow.parse_response(event,{'CONTINUE'}),report)
    def test_ambiguous_reports_are_rejected(self):
        report={'verdict':'APPROVED','summary':'Checked','findings':[]}; encoded=json.dumps(report)
        other=json.dumps({**report,'verdict':'REQUEST_CHANGES','findings':['Issue']})
        for text in (encoded+'\n'+encoded,encoded+'\n'+other,
                     '{"verdict":"UNKNOWN"}\n'+encoded):
            with self.subTest(text=text):
                event=json.dumps({'type':'text','part':{'text':text}})
                with self.assertRaisesRegex(flow.Stop,'Ambiguous final JSON verdict'):
                    flow.parse_response(event,{'APPROVED','REQUEST_CHANGES'})
    def test_only_final_text_can_supply_a_report(self):
        report={'verdict':'APPROVED','summary':'Checked','findings':[]}; encoded=json.dumps(report)
        event=lambda text: json.dumps({'type':'text','part':{'text':text}})
        for stream in (event(encoded)+'\n'+event('Not an actual report'),
                       json.dumps({'type':'tool_use','part':{'text':encoded,'state':{'output':encoded}}})+'\n'+event('Done'),
                       event(json.dumps({'example':report})),event(json.dumps([report]))):
            with self.subTest(stream=stream):
                self.assertRaises(flow.Stop,flow.parse_response,stream,{'APPROVED'})
    def test_formatted_reports_keep_schema_validation(self):
        report={'verdict':'APPROVED','summary':'Checked','findings':[]}
        invalid=[{**report,'verdict':v} for v in ('UNKNOWN',[],{})]
        invalid += [{**report,'summary':''},{**report,'summary':7},
                    {**report,'findings':'none'},{**report,'findings':['']},
                    {**report,'findings':['Problem']},{**report,'verdict':'CONTINUE'},
                    {**report,'verdict':'NEEDS_INPUT','findings':['Question']}]
        invalid += [{k:v for k,v in report.items() if k!=missing} for missing in report]
        for candidate in invalid:
            with self.subTest(report=candidate):
                event=json.dumps({'type':'text','part':{'text':'Report:\n```json\n'+json.dumps(candidate,indent=2)+'\n```\nEnd.'}})
                self.assertRaises(flow.Stop,flow.parse_response,event,{'APPROVED','CONTINUE','NEEDS_INPUT'})
    def test_malformed_reports_are_not_repaired(self):
        report=json.dumps({'verdict':'APPROVED','summary':'Checked','findings':[]})
        for text in (report[:-1],report[:-1]+',}',
                     '{"wrapper":'+report,report+'\n{"verdict":',
                     '{"verdict":\n'+report,'[\n'+report,'[[\n'+report):
            with self.subTest(text=text):
                event=json.dumps({'type':'text','part':{'text':text}})
                self.assertRaises(flow.Stop,flow.parse_response,event,{'APPROVED'})
    def test_inline_json_example_does_not_hide_the_report(self):
        report={'verdict':'REQUEST_CHANGES','summary':'Checked','findings':['I8: damaged launch resolves']}
        prose='Факт: повреждённый v2 `{"source":"pinned","config":{id:"other",…}}` разрешается.\n'
        event=json.dumps({'type':'text','part':{'text':prose+json.dumps(report)}})
        self.assertEqual(flow.parse_response(event,{'APPROVED','REQUEST_CHANGES'}),report)
    def test_broken_json_like_fragment_at_line_start_is_still_rejected(self):
        # shortcut: an invalid example alone on a line is indistinguishable from a broken container.
        report=json.dumps({'verdict':'APPROVED','summary':'Checked','findings':[]})
        for text in ('{"wrapper":'+report,'{"source":{id:"other"}}\n'+report):
            with self.subTest(text=text[:24]):
                event=json.dumps({'type':'text','part':{'text':text}})
                self.assertRaisesRegex(flow.Stop,'Malformed JSON in final assistant text',flow.parse_response,event,{'APPROVED'})
    def test_formatted_hitl_report(self):
        report={'verdict':'NEEDS_INPUT','summary':'Choose {environment}', 'findings':['Missing environment'],
                'question':{'text':'Which environment?','options':['local','container'],'action':''}}
        event=json.dumps({'type':'text','part':{'text':'Question:\n```json\n'+json.dumps(report,indent=2)+'\n```\nPlease choose.'}})
        self.assertEqual(flow.parse_response(event,flow.HUMAN_VERDICTS),report)
    def test_formatted_reports_keep_stream_validation(self):
        report={'verdict':'APPROVED','summary':'Checked','findings':[]}
        event={'type':'text','sessionID':'one','part':{'id':'report','text':'```json\n'+json.dumps(report)+'\n```'}}
        stream=json.dumps(event)
        self.assertEqual(flow.parse_response(stream+'\n'+stream,{'APPROVED'}),report)
        for reason in ('length','error','content-filter'):
            with self.subTest(reason=reason):
                suffix=json.dumps({'type':'step_finish','part':{'reason':reason}})
                self.assertRaises(flow.Stop,flow.parse_response,stream+'\n'+suffix,{'APPROVED'})
        for suffix in ('broken JSONL',json.dumps({'type':'error'}),
                       json.dumps({'type':'text','sessionID':'two','part':{'text':'Other session'}})):
            with self.subTest(suffix=suffix):
                self.assertRaises(flow.Stop,flow.parse_response,stream+'\n'+suffix,{'APPROVED'})
    def test_provider_error(self):
        retry=json.dumps({'type':'retry','error':{'type':'provider.transport'}})
        final=json.dumps({'type':'error','error':{'type':'provider.internal','status':503}})
        self.assertIsNone(flow.provider_error(retry))
        self.assertIn('503',flow.provider_error(retry+'\n'+final))
        self.assertRaises(flow.ProviderFailure,flow.parse_response,final,{'APPROVED'})
    def test_hitl_schema(self):
        report={'verdict':'NEEDS_APPROVAL','summary':'Need approval','findings':['Action'],'question':{'text':'Install?', 'action':'Install package X','options':[]}}
        event=lambda r: json.dumps({'type':'text','part':{'text':json.dumps(r)}})
        self.assertEqual(flow.parse_response(event(report),flow.HUMAN_VERDICTS),report)
        for q in ({}, {'text':'Install?'}, {'text':'Install?','action':'x','options':['yes']}):
            self.assertRaises(flow.Stop,flow.parse_response,event({**report,'question':q}),flow.HUMAN_VERDICTS)
    def test_template(self):
        self.assertEqual(flow.render_command('Run $ARGUMENTS','scoped action').count('scoped action'),1)
        self.assertIn('test',flow.render_command('Run $ARGUMENTS','test'))
        for body in ('!`echo x`','$1','{SCRIPT}','__SPECKIT_COMMAND_X__'):
            self.assertRaises(flow.Stop,flow.render_command,body,'test')

class Integration(unittest.TestCase):
    def test_ordered_scope_is_persisted_before_work_and_does_not_expand_on_retry(self):
        path='specs/001-example/tasks.md'
        self.put(path,'- [ ] T001 Prepare\n- [ ] T002 Publish\n\nBatch: T001 | socket returns selection, no model call\nBatch: T002 | confirmed PDF is published\n')
        self.commit()
        # Fake implementer tries to check the entire feature; neither attempt may reach gate.
        r=self.runflow(scenario='batch-missing')
        self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        id_,state=self.result();run=self.root/'.workflow'/id_
        self.assertEqual(state['current_batch']['tasks'],['T001'])
        self.assertEqual(state['current_batch']['criteria'],['socket returns selection, no model call'])
        self.assertIn('Checkbox changes outside batch: T002',r.stderr)
        self.assertFalse(list(run.glob('*-gate-*.stdout')))

    def test_new_run_without_approved_steps_stops_before_agents(self):
        self.config.pop('allow_unplanned_batches');self.save_config()
        r=self.runflow()
        self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertIn('batch plan',r.stderr)
        self.assertFalse(list((self.root/'.workflow').glob('*/*implementer*.command.json')))

    def test_last_batch_stays_scoped_until_feature_acceptance(self):
        self.config['gate_commands'].append([sys.executable,'-c','import os;print("SCOPE="+str(os.environ.get("SPECKIT_GATE_TASKS")))'])
        self.save_config()
        self.put('specs/001-example/tasks.md','- [ ] T001 Last\nBatch: T001 | Last check\n')
        self.commit()
        r=self.runflow('--max-iterations','1',scenario='batch-unchecked')
        self.assertEqual(r.returncode,1,r.stdout+r.stderr)
        id_,_=self.result()
        r=self.runflow('--resume',id_,'--one-batch',scenario='batch-revalidate')
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        self.assertEqual(self.result()[1]['status'],'BATCH_ACCEPTED')
        for i in (1,2):
            with self.subTest(iteration=i):
                log=self.root/'.workflow'/id_/f'{i:03d}-gate-e{i:03d}.stdout'
                self.assertIn('\nSCOPE=T001\n',log.read_text())

    def test_stop_after_first_approved_step_and_resume_in_order(self):
        self.config['gate_commands'].append([sys.executable,'-c','import os;print("SCOPE="+str(os.environ.get("SPECKIT_GATE_TASKS")))'])
        self.save_config()
        self.put('specs/001-example/tasks.md','- [ ] T001 First\n- [ ] T002 Second\nBatch: T001 | First check\nBatch: T002 | Second check\n')
        self.commit()
        r=self.runflow('--one-batch',scenario='batches')
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        id_,s=self.result()
        self.assertEqual((s['status'],s['attempt']),('BATCH_ACCEPTED',1))
        self.assertNotIn('feature_acceptance',s)
        self.assertEqual(self.runflow('--resume',id_,scenario='batches').returncode,0)
        self.assertEqual(self.result()[1]['status'],'SUCCESS')
        run=self.root/'.workflow'/id_
        for iteration,scope in ((1,'T001'),(2,'None')):
            log,=run.glob(f'{iteration:03d}-gate-*.stdout')
            self.assertIn('\nSCOPE='+scope+'\n',log.read_text())

    def test_rejection_cannot_order_work_for_later_step(self):
        self.put('specs/001-example/tasks.md','- [ ] T001 First\n- [ ] T002 Second\nBatch: T001 | First check\nBatch: T002 | Second check\n')
        self.commit()
        r=self.runflow(scenario='ordered-bad-check')
        self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertIn('Missing next_check',r.stderr)
        self.assertFalse(self.result()[1]['open_findings'])

    def test_doctor_rejects_incomplete_or_overlapping_plan(self):
        for rows in ('Batch: T001 | one\n','Batch: T001 T002 | one\nBatch: T002 | two\n'):
            self.put('specs/001-example/tasks.md','- [ ] T001 First\n- [ ] T002 Second\n'+rows)
            r=self.runflow('--doctor')
            self.assertEqual(r.returncode,2,r.stdout+r.stderr)
            self.assertIn('batch plan',r.stderr)

    def test_ordered_rework_repeats_first_probe_before_next_step(self):
        self.put('specs/001-example/tasks.md','- [ ] T001 First\n- [ ] T002 Second\nBatch: T001 | First check\nBatch: T002 | Second check\n')
        self.commit()
        r=self.runflow('--one-batch',scenario='ordered-rework')
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        id_,s=self.result(); self.assertEqual(s['attempt'],2)
        run=self.root/'.workflow'/id_
        retry=json.loads((run/'002-implementer-e001-h001.command.json').read_text())['argv'][-1]
        self.assertIn('probe from review',retry)
        self.assertEqual(s['current_batch']['tasks'],['T001'])
        self.assertFalse(s['open_findings'])

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        def put(name,data):
            p=self.root/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_text(data);return p
        self.put=put
        self.fake=put('fake-opencode',FAKE);self.fake.chmod(0o755)
        self.env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','FAKE_VERSION':'1.2.3'}
        self.git('init','-q','-b','001-example');self.git('config','user.name','Test');self.git('config','user.email','test@example.invalid')
        put('specs/001-example/spec.md','# Approved spec');put('specs/001-example/plan.md','# Approved plan');put('specs/001-example/tasks.md','- [ ] T001 Implement app\n');put('.specify/memory/constitution.md','# Constitution')
        put('.specify/scripts/bash/check-prerequisites.sh','#!/bin/bash\nprintf \'{"FEATURE_DIR":"%s","AVAILABLE_DOCS":[]}\\n\' "$SPECIFY_FEATURE_DIRECTORY"\n')
        put('.opencode/commands/speckit.implement.md','---\ndescription: Implement\n---\nImplement tasks. $ARGUMENTS\n')
        put('app.py','initial');put('.gitignore','/.workflow/\nautomation/\n.opencode/agents/\n')
        for role in ('implementer',*flow.REVIEWERS): put(f'.opencode/agents/sdd-{role}.md','---\npermission:\n  edit: deny\n---\nRole\n')
        target=self.root/'automation/speckit';target.mkdir(parents=True)
        for name in ('implement.py','verify.py'): shutil.copy(HERE/name,target/name)
        self.config={'opencode':str(self.fake),'gate_commands':[[sys.executable,'-c','from pathlib import Path; assert Path("app.py").read_text()=="ready"']],'timeout_seconds':20,'max_iterations':4,'stagnation_limit':2,'allow_shell_execution':True,'allow_template_fallback':False,'provider_retry_limit':0}
        self.config['allow_unplanned_batches']=True  # Compatibility fixtures for pre-plan v3.
        self.save_config();self.commit()
    def save_config(self): self.put('automation/speckit/config.json',json.dumps(self.config))
    def git(self,*args): return subprocess.check_output(['git',*args],cwd=self.root,stderr=subprocess.STDOUT)
    def commit(self):
        self.git('add','.')
        try: self.git('commit','-qm','setup')
        except subprocess.CalledProcessError: pass
    def runflow(self,*args,scenario='normal',input_text=None):
        return subprocess.run([sys.executable,'automation/speckit/implement.py','--feature','specs/001-example',*args],cwd=self.root,env={**self.env,'SCENARIO':scenario},text=True,capture_output=True,input=input_text,timeout=90)
    def result(self):
        p=list((self.root/'.workflow').glob('*/state.json'));self.assertEqual(len(p),1);return p[0].parent.name,json.loads(p[0].read_text())
    def test_cycle(self):
        r=self.runflow();self.assertEqual(r.returncode,0,r.stdout+r.stderr);_,s=self.result();self.assertEqual((s['status'],s['attempt']),('SUCCESS',2));self.assertEqual((self.root/'app.py').read_text(),'ready')
    def test_retries_only_reviewer_after_stop_without_verdict(self):
        self.config['models']={'security-reviewer':'fixture/security-model'};self.save_config()
        r=self.runflow('--max-iterations','1',scenario='verdict-once');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        id_,state=self.result();run=self.root/'.workflow'/id_
        for role,count in (('implementer',1),('code-reviewer',1),('security-reviewer',2),('spec-reviewer',1)):
            self.assertEqual(len(list(run.glob(f'*-{role}-*.command.json'))),count)
        self.assertEqual(len(list(run.glob('*-gate-*.stdout'))),1)
        first,retry=[json.loads((run/f'001-security-reviewer-e001-h001{suffix}.command.json').read_text()) for suffix in ('','-v002')]
        self.assertEqual(first['argv'][:-1],retry['argv'][:-1]);self.assertEqual(retry['model'],'fixture/security-model')
        def context(call): return json.loads(call['argv'][-1].split('Batch protocol context: ')[-1].splitlines()[0])
        self.assertEqual(context(first),context(retry))
        self.assertEqual(state['attempt'],1);self.assertEqual(state['status'],'SUCCESS')

    def test_missing_verdict_retry_is_bounded_and_does_not_accept(self):
        self.commit_config();head=self.git('rev-parse','HEAD')
        r=self.runflow(scenario='verdict-always');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        id_,state=self.result();run=self.root/'.workflow'/id_
        logs=list(run.glob('*-security-reviewer-*.stdout'));self.assertEqual(len(logs),2)
        for log in logs: self.assertIn(log.name,r.stderr)
        check=state['current_batch']['checks'][-1]
        self.assertEqual(set(check['reports']),{'code-reviewer'});self.assertNotIn('commit',check)
        self.assertEqual(self.git('rev-parse','HEAD'),head);self.assertEqual(state['status'],'ERROR')
        self.assertFalse(list(run.glob('*-spec-reviewer-*.stdout')))

    def test_missing_verdict_retry_budget_survives_protocol_correction(self):
        r=self.runflow(scenario='verdict-correction');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        id_,state=self.result();run=self.root/'.workflow'/id_
        self.assertEqual(len(list(run.glob('*-security-reviewer-*.stdout'))),3)
        self.assertEqual(len(list(run.glob('*-security-reviewer-*-v002.stdout'))),1)
        self.assertIn('Missing final JSON verdict',r.stderr)
        check=state['current_batch']['checks'][-1]
        self.assertEqual([p['status'] for p in check['protocol_attempts']['security-reviewer']],['rejected'])

    def assert_missing_verdict_not_retried(self,scenario,role,status):
        r=self.runflow(scenario=scenario);self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        id_,state=self.result();run=self.root/'.workflow'/id_
        self.assertEqual(len(list(run.glob(f'*-{role}-*.stdout'))),1)
        self.assertEqual(state['status'],status)

    def test_missing_verdict_implementer_is_not_retried(self):
        self.assert_missing_verdict_not_retried('verdict-implementer','implementer','ERROR')

    def test_missing_verdict_without_terminal_stop_is_not_retried(self):
        self.assert_missing_verdict_not_retried('verdict-no-stop','security-reviewer','ERROR')

    def test_missing_verdict_after_nonzero_exit_is_not_retried(self):
        self.assert_missing_verdict_not_retried('verdict-nonzero','security-reviewer','ERROR')

    def test_missing_verdict_after_reviewer_mutation_is_not_retried(self):
        self.assert_missing_verdict_not_retried('verdict-mutation','security-reviewer','PROTECTION_VIOLATION')
    def test_batches_pass_through_gate_and_reviews(self,scenario='batches'):
        self.put('specs/001-example/tasks.md','- [ ] T001 First batch\n- [ ] T002 Next batch\n');self.commit()
        r=self.runflow(scenario=scenario);self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        id_,state=self.result();self.assertEqual((state['status'],state['attempt']),('SUCCESS',2))
        self.assertEqual([b['status'] for b in state['batches']],['accepted','accepted'])
        self.assertEqual([b['tasks'] for b in state['batches']],[['T001'],['T002']])
        self.assertEqual(state['feature_acceptance']['workspace'],state['batches'][-1]['checks'][-1]['workspace'])
        self.assertIn('B001 accepted',r.stdout)
        self.assertEqual(state['batches'][0]['attempts'],[{'execution':1,'iteration':1}])
        run=self.root/'.workflow'/id_
        first=json.loads((run/'001-implementer-e001-h001.json').read_text())
        self.assertEqual(first['verdict'],'CONTINUE');self.assertEqual(first['findings'],['T002: next batch'])
        for i in (1,2):
            self.assertTrue((run/f'{i:03d}-gate-e001.stdout').is_file())
            for role in flow.REVIEWERS:
                self.assertEqual(json.loads((run/f'{i:03d}-{role}-e001-h001.json').read_text())['verdict'],'APPROVED')
    def commit_config(self):
        self.config.update(commit_batches=True);self.save_config();self.commit()

    def test_accepted_batches_create_local_commits(self):
        self.commit_config();self.two_tasks()
        r=self.runflow(scenario='batches');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        _,state=self.result()
        self.assertEqual(self.git('log','--format=%s','-2').decode().splitlines(),['B002: Change for B002','B001: Change for B001'])
        self.assertIn('Implements the declared batch',self.git('log','--format=%b','-1').decode())
        self.assertEqual(self.git('status','--porcelain','--untracked-files=normal').strip(),b'')
        for batch in state['batches']:
            self.assertEqual(batch['checks'][-1]['commit']['status'],'committed')
            self.assertEqual(len(batch['checks'][-1]['commit']['sha']),40)
        self.assertIn('commit=committed',r.stdout)

    def test_batch_commits_tracked_paths_under_ignored_directory(self):
        self.commit_config();self.two_tasks()
        tracked='src/automation/reload.rs'
        self.put(tracked,'original')
        self.git('add','-f','--',tracked)  # Fixture: the file was tracked before the ignore rule.
        self.git('commit','-qm','Add existing source file')
        r=self.runflow(scenario='batches-ignored-tracked')
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        _,state=self.result()
        check=state['batches'][0]['checks'][-1]
        oid=check['commit']['sha']
        self.assertEqual(self.git('rev-parse',oid+'^{tree}').decode().strip(),check['candidate_tree'])
        self.assertEqual(self.git('show',f'{oid}:{tracked}'),b'updated')
        self.assertEqual(self.git('show',f'{oid}:new.txt'),b'new')
        self.assertEqual(self.git('ls-tree','--name-only',oid,'--','src/automation/scratch.rs'),b'')
        self.assertEqual((self.root/'src/automation/scratch.rs').read_text(),'ignored')
        self.assertEqual(self.git('status','--porcelain'),b'')

    def test_rejected_batch_is_not_committed(self):
        self.commit_config()
        self.put('specs/001-example/tasks.md','- [X] T001 Previous batch\n- [ ] T002 Next batch\n')
        self.put('.opencode/commands/speckit.implement.md','---\ndescription: Implement\n---\nT001: primary acceptance before new tasks. $ARGUMENTS\n')
        self.commit()
        r=self.runflow(scenario='batch-rework');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        subjects=self.git('log','--format=%s').decode().splitlines()
        self.assertEqual([s for s in subjects if s.startswith('B00')],['B002: Change for B002','B001: Change for B001'])

    def test_failed_commit_is_finalized_once_on_resume(self):
        self.commit_config();self.two_tasks()
        hook=self.root/'.git/hooks/pre-commit';hook.write_text('#!/bin/sh\nexit 1\n');hook.chmod(0o755)
        r=self.runflow(scenario='batches');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertIn('Commit failed',r.stderr)
        id_,state=self.result();self.assertEqual(state['batches'][0]['status'],'accepted')
        self.assertNotIn('commit',state['batches'][0]['checks'][-1])
        before=int(self.git('rev-list','--count','HEAD').decode().strip())
        hook.unlink()
        r=self.runflow('--resume',id_,scenario='batches');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        self.assertEqual(int(self.git('rev-list','--count','HEAD').decode().strip())-before,2)
        self.assertEqual(self.git('log','--format=%s','-2').decode().splitlines(),['B002: Change for B002','B001: Change for B001'])

    def test_resume_adopts_commit_written_before_checkpoint(self):
        self.commit_config();self.two_tasks()
        r=self.runflow('--max-iterations','1',scenario='batches');self.assertEqual(r.returncode,1,r.stdout+r.stderr)
        id_,state=self.result();run=self.root/'.workflow'/id_
        head=self.git('rev-parse','HEAD').decode().strip()
        state['baseline']['<HEAD>']=self.git('rev-parse','HEAD^').decode().strip()
        state['baseline']['<INDEX>']='before-commit'
        del state['batches'][0]['checks'][-1]['commit']
        state['current_batch']=state['batches'][0]
        flow.dump(run/'state.json',state)
        r=self.runflow('--resume',id_,scenario='batches');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        state=self.result()[1]
        commit=state['batches'][0]['checks'][-1]['commit']
        self.assertEqual((commit['sha'],commit['recovered']),(head,True))
        subjects=self.git('log','--format=%s').decode().splitlines()
        self.assertEqual(len([s for s in subjects if s.startswith('B001:')]),1)
    def test_fresh_run_after_accepted_prefix_reviews_whole_feature(self):
        self.config['feature_review_base']=self.git('rev-parse','HEAD').decode().strip()
        self.save_config()
        self.put('app.py','draft')
        self.put('specs/001-example/tasks.md','- [X] T001 First\n- [ ] T002 Second\nBatch: T001 | First check\nBatch: T002 | Second check\n')
        self.commit()
        r=self.runflow()
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        id_,state=self.result()
        self.assertEqual(state['feature_acceptance']['batch'],'B002')
        self.assertIn('-initial',(self.root/'.workflow'/id_/'diff.txt').read_text())

    def test_doctor_rejects_unrelated_or_symbolic_review_base(self):
        other=self.git('commit-tree','HEAD^{tree}','-m','unrelated').decode().strip()
        self.git('tag','-a','release','-m','tag object')
        for base in ('HEAD',other,self.git('rev-parse','release').decode().strip()):
            with self.subTest(base=base):
                self.config['feature_review_base']=base
                self.save_config()
                r=self.runflow('--doctor')
                self.assertEqual(r.returncode,2,r.stdout+r.stderr)
                self.assertIn('feature_review_base',r.stderr)

    def test_rehash_cannot_hide_commits_from_final_review(self):
        self.commit_config();self.two_tasks()
        r=self.runflow('--max-iterations','1',scenario='batches')
        self.assertEqual(r.returncode,1,r.stdout+r.stderr)
        id_,state=self.result()
        self.config['feature_review_base']=self.git('rev-parse','HEAD').decode().strip()
        self.save_config()
        r=self.runflow('--resume',id_,'--rehash-configs')
        self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertIn('feature_review_base',r.stderr)
        self.assertEqual(self.result()[1],state)

    def test_final_review_diff_spans_committed_batches(self):
        self.commit_config();self.two_tasks()
        r=self.runflow(scenario='batches');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        id_,_=self.result();diff=(self.root/'.workflow'/id_/'diff.txt').read_text()
        self.assertIn('-initial',diff);self.assertIn('+ready',diff);self.assertIn('T001',diff)

    def test_committed_batch_does_not_force_revalidation(self):
        self.commit_config();self.two_tasks()
        r=self.runflow('--max-iterations','1',scenario='batches');self.assertEqual(r.returncode,1,r.stdout+r.stderr)
        id_,state=self.result();self.assertEqual(state['batches'][0]['checks'][-1]['commit']['status'],'committed')
        r=self.runflow('--resume',id_,scenario='batches');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        state=self.result()[1]
        self.assertEqual([b['kind'] for b in state['batches']],['implementation','implementation'])

    def test_commit_batch_recognizes_an_existing_commit(self):
        self.put('extra.txt','x');self.git('add','.');self.commit()
        parent=self.git('rev-parse','HEAD^').decode().strip()
        with patch.object(flow,'ROOT',self.root):
            receipt={'candidate_tree':self.git('rev-parse','HEAD^{tree}').decode().strip(),'workspace':flow.workspace()}
            entry=flow.commit_batch({'id':'B001','commit':{'subject':'Meaningful subject','body':'Body'}},receipt,receipt['workspace'],parent)
        self.assertEqual((entry['status'],entry['recovered']),('committed',True))

    def test_changed_paths_and_tree_include_deletions(self):
        (self.root/'app.py').unlink()
        with patch.object(flow,'ROOT',self.root):
            self.assertEqual(flow.changed_paths(),['app.py'])
            self.assertNotEqual(flow.snapshot_tree(['app.py']),self.git('rev-parse','HEAD^{tree}').decode().strip())

    def test_batches_with_template_fallback(self):
        self.env['FAKE_VERSION']='2.3.0'
        self.config['allow_template_fallback']=True;self.save_config()
        for role in ('implementer',*flow.REVIEWERS):self.put(f'.opencode/agents/sdd-{role}.md','---\npermissions: []\n---\nRole\n')
        self.test_batches_pass_through_gate_and_reviews()
    def test_formatted_batches_pass_through_gate_and_reviews(self):
        self.test_batches_pass_through_gate_and_reviews(scenario='formatted-batches')
    def test_primary_acceptance_and_rework_precede_next_batch(self):
        self.put('specs/001-example/tasks.md','- [X] T001 Previous batch\n- [ ] T002 Next batch\n')
        self.put('.opencode/commands/speckit.implement.md','---\ndescription: Implement\n---\nT001: primary acceptance before new tasks. $ARGUMENTS\n')
        self.commit()
        r=self.runflow(scenario='batch-rework');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        id_,state=self.result();self.assertEqual((state['status'],state['attempt']),('SUCCESS',3))
        run=self.root/'.workflow'/id_
        first=json.loads((run/'001-implementer-e001-h001.json').read_text())
        second=json.loads((run/'002-implementer-e001-h001.json').read_text())
        self.assertEqual(first['findings'],['T001: fix failed gate'])
        self.assertEqual(second['findings'],['T002: next batch'])
        self.assertIn('EXIT CODE: 1',(run/'001-gate-e001.stdout').read_text())
        for i in (1,2,3):
            for role in flow.REVIEWERS:
                report=json.loads((run/f'{i:03d}-{role}-e001-h001.json').read_text())
                self.assertEqual(report['verdict'],'REQUEST_CHANGES' if i==1 else 'APPROVED')
        for command in run.glob('*.command.json'):
            c=json.loads(command.read_text());role=c['argv'][c['argv'].index('--agent')+1]
            contract=flow.IMPLEMENTATION_CONTRACT if role=='sdd-implementer' else flow.REVIEW_CONTRACT
            self.assertIn(contract,c['argv'][-1])
    def two_tasks(self):
        self.put('specs/001-example/tasks.md','- [ ] T001 First\n- [ ] T002 Next\n');self.commit()
    def test_batch_cannot_change_before_acceptance(self):
        self.two_tasks()
        r=self.runflow(scenario='batch-escape');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertIn('Unaccepted batch scope changed',r.stderr)
        state=self.result()[1];self.assertEqual(state['current_batch']['id'],'B001')
        self.assertNotEqual(state['current_batch']['status'],'accepted')
        self.assertIn('[ ] T002',(self.root/'specs/001-example/tasks.md').read_text())
    def test_unchecked_batch_cannot_be_accepted_even_with_three_approvals(self):
        r=self.runflow('--max-iterations','1',scenario='batch-unchecked');self.assertEqual(r.returncode,1,r.stdout+r.stderr)
        state=self.result()[1];self.assertEqual(state['current_batch']['status'],'needs_changes')
        self.assertIn('Unchecked batch tasks',state['current_batch']['checks'][-1]['errors'][0])
    def test_batch_cannot_check_tasks_outside_its_scope(self):
        self.two_tasks()
        r=self.runflow(scenario='batch-outside');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertIn('Checkbox changes outside batch',r.stderr)
    def test_batch_report_schema_is_required(self):
        r=self.runflow(scenario='batch-missing');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertIn('Missing batch declaration for B001',r.stderr)
    def test_implementer_corrects_a_missing_declaration_once(self):
        r=self.runflow(scenario='implementer-missing-batch-once')
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        self.assertIn('implementer: correcting report once: Missing batch declaration for B001',r.stdout)
        id_,state=self.result();self.assertEqual(state['status'],'SUCCESS')
        run=self.root/'.workflow'/id_
        calls={p.name:json.loads(p.read_text()) for p in run.glob('*-implementer-*.command.json')}
        self.assertEqual(sorted(calls),['001-implementer-e001-h001-r002.command.json','001-implementer-e001-h001.command.json'])
        first=calls['001-implementer-e001-h001.command.json']
        second=calls['001-implementer-e001-h001-r002.command.json']
        self.assertIn('--command',first['argv'])
        self.assertNotIn('--command',second['argv'])
        prompt=second['argv'][-1]
        self.assertIn('Report correction: Missing batch declaration for B001',prompt)
        self.assertIn('Checkboxes changed versus the checkpoint: T001',prompt)
    def test_second_missing_declaration_stops_without_a_third_call(self):
        r=self.runflow(scenario='implementer-missing-batch-twice')
        self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertIn('STOP: Missing batch declaration for B001',r.stderr)
        self.assertEqual(self.result()[1]['status'],'ERROR')
        id_,_=self.result()
        self.assertEqual(len(list((self.root/'.workflow'/id_).glob('*-implementer-*.command.json'))),2)
    def test_report_correction_cannot_change_the_workspace(self):
        r=self.runflow(scenario='implementer-mutates-on-correction')
        self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertIn('changed the workspace during report correction',r.stderr)
        self.assertEqual(self.result()[1]['status'],'PROTECTION_VIOLATION')
        self.assertEqual((self.root/'app.py').read_text(),'tampered during correction')
    def test_fixed_batch_report_can_omit_batch_after_human_approval(self):
        self.two_tasks()
        r=self.runflow('--max-iterations','1',scenario='batch-escape')
        self.assertEqual(r.returncode,1,r.stdout+r.stderr)
        id_,orig=self.result();run=self.root/'.workflow'/id_
        expected={k:orig['current_batch'][k] for k in ('id','tasks','criteria')}
        r=self.runflow('--resume',id_,'--max-iterations','2','--non-interactive',scenario='hitl-fixed-batch')
        self.assertEqual(r.returncode,5,r.stdout+r.stderr)
        r=self.runflow('--resume',id_,'--answer','Q001',input_text='approve\n')
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        r=self.runflow('--resume',id_,'--max-iterations','2',scenario='hitl-fixed-batch')
        self.assertEqual(r.returncode,1,r.stdout+r.stderr)
        batch=self.result()[1]['current_batch']
        self.assertEqual({k:batch[k] for k in expected},expected)
        self.assertEqual((batch['checks'][-1]['gate_exit'],batch['checks'][-1]['iteration']),(0,2))
        self.assertEqual(set(batch['checks'][-1]['reports']),set(flow.REVIEWERS))
        self.assertEqual(json.loads((run/'feedback.json').read_text())[0]['batch'],expected)
        self.assertNotIn('batch',json.loads((run/'002-implementer-e003-h001.json').read_text()))
        prompt=json.loads((run/'002-implementer-e003-h001.command.json').read_text())['argv'][-1]
        self.assertIn(f'Checkbox checkpoint (read only): .workflow/{id_}/state.json',prompt)
        self.assertIn('Перед локальным Quality Gate сравни текущие чекбоксы',prompt)
    def test_reviewer_cannot_approve_another_batch(self):
        r=self.runflow(scenario='batch-foreign');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertIn('Reviewer batch mismatch',r.stderr)
    def test_finding_disappearance_does_not_close_it(self):
        r=self.runflow('--max-iterations','2',scenario='batch-omit-closure');self.assertEqual(r.returncode,1,r.stdout+r.stderr)
        state=self.result()[1];self.assertEqual(len(state['open_findings']),3)
        self.assertEqual(state['current_batch']['status'],'needs_changes')
        self.assertIn('Unresolved findings',state['current_batch']['checks'][-1]['errors'][-1])
    def test_unknown_finding_closure_is_rejected(self):
        r=self.runflow(scenario='batch-unknown-closure');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertIn('Unknown resolved finding',r.stderr)
    def test_handoff_carries_blockers_but_not_approvals(self):
        self.put('specs/001-example/tasks.md','- [ ] T001 First\nBatch: T001 | First check\n')
        self.commit()
        issue={'role':'qa-reviewer','id':'QA-1','text':'Missing proof','batch':'B015'}
        self.put('automation/speckit/handoff.json',json.dumps({
            'feature':'specs/001-example','head':self.git('rev-parse','HEAD').decode().strip(),
            'open_findings':[{**issue,'deferral':{'tasks':['T999']}}],'feature_acceptance':{'batch':'B015'}}))
        r=self.runflow('--one-batch',scenario='batch-revalidate')
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        id_,state=self.result()
        cmd=json.loads((self.root/'.workflow'/id_/'001-implementer-e001-h001.command.json').read_text())
        context=json.loads(cmd['argv'][-1].split('Batch protocol context: ')[-1].splitlines()[0])
        self.assertEqual(context['open_findings'],[{**issue,'role':'spec-reviewer'}])
        self.assertNotIn('feature_acceptance',state)
        self.assertEqual(state['current_batch']['checks'][0]['reports']['spec-reviewer']['resolved_findings'],['QA-1'])
        self.assertFalse(state['open_findings'])
        r=self.runflow('--resume',id_,scenario='batch-early')
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        self.assertEqual(self.result()[1]['feature_acceptance']['reports']['spec-reviewer']['resolved_findings'],[])

    def test_invalid_handoff_stops_before_creating_run(self):
        issue={'role':'qa-reviewer','id':'QA-1','text':'Missing proof','batch':'B001'}
        valid={'feature':'specs/001-example','head':self.git('rev-parse','HEAD').decode().strip(),'open_findings':[issue]}
        for change in ({'head':'0'*40},{'feature':'specs/other'},{'open_findings':[issue,issue]},
                       {'open_findings':[{**issue,'id':'bad id'}]},{'open_findings':[None]},
                       {'open_findings':[{**issue,'role':'code-reviewer'}]},
                       {'open_findings':[issue,{**issue,'role':'spec-reviewer'}]}):
            with self.subTest(change=change):
                self.put('automation/speckit/handoff.json',json.dumps({**valid,**change}))
                r=self.runflow()
                self.assertEqual(r.returncode,2,r.stdout+r.stderr)
                self.assertIn('handoff',r.stderr)
                self.assertFalse(list((self.root/'.workflow').glob('*/state.json')))

    def test_findings_survive_resume_and_are_explicitly_closed(self):
        r=self.runflow('--max-iterations','1');self.assertEqual(r.returncode,1,r.stdout+r.stderr)
        id_,before=self.result();self.assertEqual(len(before['open_findings']),3)
        r=self.runflow('--resume',id_);self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        state=self.result()[1];self.assertEqual(state['open_findings'],[])
        batch=state['batches'][0];self.assertEqual(batch['status'],'accepted');self.assertEqual(len(batch['checks']),2)
        for role in flow.REVIEWERS:
            self.assertEqual(batch['checks'][-1]['reports'][role]['resolved_findings'],[{'code-reviewer':'CR-F1','security-reviewer':'SEC-F1','spec-reviewer':'SPEC-F1'}[role]])
    def test_protocol_correction_only_reinvokes_spec_once_with_legacy_model(self):
        self.config['models']={'qa-reviewer':'fixture/qa-model'};self.save_config();self.commit()
        r=self.runflow('--max-iterations','1',scenario='protocol-correct');self.assertEqual(r.returncode,1,r.stdout+r.stderr)
        id_,state=self.result();run=self.root/'.workflow'/id_
        self.assertEqual(len(list(run.glob('*-spec-reviewer-*.command.json'))),2)
        self.assertEqual(len(list(run.glob('*-implementer-*.command.json'))),1)
        self.assertEqual(len(list(run.glob('*-gate-*.stdout'))),1)
        commands=[json.loads(p.read_text()) for p in run.glob('*-spec-reviewer-*.command.json')]
        self.assertEqual([c['model'] for c in commands],['fixture/qa-model']*2)
        self.assertTrue(all(c['argv'][c['argv'].index('--agent')+1]=='sdd-spec-reviewer' for c in commands))
        attempts=state['current_batch']['checks'][-1]['protocol_attempts']['spec-reviewer']
        self.assertEqual([a['status'] for a in attempts],['rejected','valid'])
        self.assertIn('code-reviewer',attempts[0]['error'])
        self.assertEqual([f['role'] for f in state['open_findings']],list(flow.REVIEWERS))
        self.assertEqual(state['open_findings'][-1]['id'],'SPEC-F1')
    def test_second_invalid_protocol_report_stops_without_changing_spec_ledger(self):
        r=self.runflow(scenario='protocol-repeat');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        id_,state=self.result();run=self.root/'.workflow'/id_
        self.assertEqual(len(list(run.glob('*-spec-reviewer-*.command.json'))),2)
        self.assertFalse(any(f['role']=='spec-reviewer' for f in state['open_findings']))
        self.assertIn('Unknown resolved finding',state['last_error'])
        self.assertIn('CR-F1',state['last_error'])
    def test_protocol_correction_cannot_modify_the_snapshot(self):
        r=self.runflow(scenario='protocol-mutate');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        state=self.result()[1];self.assertEqual(state['status'],'PROTECTION_VIOLATION')
        self.assertFalse(any(f['role']=='spec-reviewer' for f in state['open_findings']))
    def test_protocol_correction_keeps_provider_and_jsonl_failures_distinct(self):
        r=self.runflow(scenario='protocol-provider');self.assertEqual(r.returncode,4,r.stdout+r.stderr)
        id_,state=self.result();run=self.root/'.workflow'/id_
        self.assertEqual(len(list(run.glob('*-spec-reviewer-*.command.json'))),2)
        self.assertEqual(state['status'],'PROVIDER_ERROR')
    def test_broken_jsonl_does_not_trigger_protocol_correction(self):
        r=self.runflow(scenario='protocol-broken');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        id_,state=self.result();run=self.root/'.workflow'/id_
        self.assertEqual(len(list(run.glob('*-spec-reviewer-*.command.json'))),1)
        self.assertEqual(state['last_error'],'Malformed CLI JSONL; inspect raw log')
    def test_protocol_correction_uses_separate_hitl_log_names(self):
        r=self.runflow('--max-iterations','1','--non-interactive',scenario='protocol-hitl');self.assertEqual(r.returncode,5,r.stdout+r.stderr)
        id_,state=self.result();run=self.root/'.workflow'/id_
        self.assertEqual(state['status'],'WAITING_FOR_HUMAN')
        self.assertTrue((run/'001-spec-reviewer-e001-h001-r002.command.json').is_file())
        self.assertTrue((run/'001-spec-reviewer-e001-h001.json').is_file())
        r=self.runflow('--resume',id_,'--answer','Q001',input_text='local\n');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        r=self.runflow('--resume',id_,'--max-iterations','1',scenario='protocol-hitl');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        self.assertEqual(self.result()[1]['status'],'SUCCESS')
    def debt_checkpoint(self,active=True):
        self.two_tasks()
        r=self.runflow('--max-iterations','1',scenario='batch-early');self.assertEqual(r.returncode,1,r.stdout+r.stderr)
        id_,state=self.result();run=self.root/'.workflow'/id_
        state['current_batch']=state['batches'][-1]
        if active:state['current_batch']['status']='needs_changes'
        state['open_findings']=[{'role':role,'id':prefix+'debt','text':'Future T002 requirement','batch':'legacy'} for role,prefix in flow.FINDING_PREFIXES.items()]
        flow.dump(run/'state.json',state)
        return id_,run,state
    def test_future_findings_can_be_deferred_without_being_closed(self):
        id_,run,_=self.debt_checkpoint()
        r=self.runflow('--resume',id_,'--max-iterations','2',scenario='protocol-defer');self.assertEqual(r.returncode,1,r.stdout+r.stderr)
        state=self.result()[1];self.assertEqual(state['current_batch']['status'],'accepted')
        self.assertEqual(len(state['open_findings']),3)
        self.assertTrue(all('deferral' in f for f in state['open_findings']))
        self.assertNotIn('feature_acceptance',state)
        # Rehash must retain debt and make its old environment approval stale.
        before=state['open_findings'];self.config['timeout_seconds']=21;self.save_config()
        r=self.runflow('--resume',id_,'--rehash-configs');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        self.assertEqual(self.result()[1]['open_findings'],before)
        with patch.object(flow,'ROOT',self.root):
            blockers=flow.blocking_findings(self.result()[1],state['current_batch'],self.root/'specs/001-example/tasks.md',flow.workspace(),'batch')
        self.assertEqual(len(blockers),3)
    def test_silence_by_one_owner_does_not_defer_their_finding(self):
        id_,_,_=self.debt_checkpoint()
        r=self.runflow('--resume',id_,'--max-iterations','2',scenario='protocol-defer-missing');self.assertEqual(r.returncode,1,r.stdout+r.stderr)
        state=self.result()[1];self.assertEqual(state['current_batch']['status'],'needs_changes')
        self.assertIn('spec-reviewer/SPEC-debt',state['current_batch']['checks'][-1]['errors'][-1])
    def test_final_feature_review_never_ignores_open_future_debt(self):
        id_,_,_=self.debt_checkpoint(active=False)
        r=self.runflow('--resume',id_,'--max-iterations','2',scenario='protocol-final');self.assertEqual(r.returncode,1,r.stdout+r.stderr)
        state=self.result()[1];self.assertNotIn('feature_acceptance',state)
        self.assertEqual(state['current_batch']['checks'][-1]['scope'],'feature')
        self.assertEqual(state['current_batch']['status'],'needs_changes')
    def test_deferring_during_final_review_is_a_protocol_error(self):
        id_,_,_=self.debt_checkpoint(active=False)
        r=self.runflow('--resume',id_,'--max-iterations','2',scenario='protocol-defer-final');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        state=self.result()[1];self.assertNotIn('feature_acceptance',state)
        self.assertEqual(len(state['open_findings']),3)
        self.assertIn('final feature',state['last_error'])
    def test_agent_cannot_forge_batch_checkpoint(self):
        r=self.runflow(scenario='batch-checkpoint-tamper');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertEqual(self.result()[1]['status'],'PROTECTION_VIOLATION')
        self.assertIn('checkpoint/feedback',self.result()[1]['last_error'])
    def test_deleted_feedback_is_a_protection_violation(self):
        r=self.runflow(scenario='batch-feedback-delete');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertEqual(self.result()[1]['status'],'PROTECTION_VIOLATION')
        self.assertIn('checkpoint/feedback',self.result()[1]['last_error'])
    def test_gate_cannot_forge_batch_checkpoint(self):
        self.config['gate_commands']=[[sys.executable,'-c','from pathlib import Path; next(Path(".workflow").glob("*/state.json")).write_text("{}")']]
        self.save_config();self.commit()
        r=self.runflow();self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertEqual(self.result()[1]['status'],'PROTECTION_VIOLATION')
        self.assertIn('checkpoint/feedback',self.result()[1]['last_error'])
    def test_findings_survive_failure_of_later_reviewer(self):
        r=self.runflow(scenario='late-broken');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        state=self.result()[1];self.assertNotEqual(state['current_batch']['status'],'accepted')
        self.assertEqual([f['role'] for f in state['open_findings']],['code-reviewer'])
        self.assertEqual(list(state['current_batch']['checks'][-1]['reports']),['code-reviewer'])
    def test_implemented_with_pending_tasks_is_not_feature_success(self):
        self.two_tasks()
        r=self.runflow('--max-iterations','1',scenario='batch-early');self.assertEqual(r.returncode,1,r.stdout+r.stderr)
        state=self.result()[1];self.assertEqual(state['current_batch']['status'],'accepted')
        self.assertNotIn('feature_acceptance',state)
    def test_rejected_feature_gets_scoped_review_before_new_acceptance(self):
        self.put('specs/001-example/tasks.md','- [ ] T001 First\n- [ ] T002 Second\nBatch: T001 | First check\nBatch: T002 | Second check\n')
        self.config['gate_commands'].append([sys.executable,'-c','import os;print("SCOPE="+str(os.environ.get("SPECKIT_GATE_TASKS")))'])
        self.save_config();self.commit()
        r=self.runflow(scenario='batch-final-reject')
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        id_,state=self.result()
        self.assertEqual(state['feature_acceptance']['iteration'],4)
        self.assertFalse(state['open_findings'])
        for i,scope in enumerate(('T001','None','T001 T002','None'),1):
            log=self.root/'.workflow'/id_/f'{i:03d}-gate-e001.stdout'
            self.assertIn('\nSCOPE='+scope+'\n',log.read_text())

    def test_final_feature_review_can_reject_after_earlier_batch_acceptance(self):
        self.two_tasks()
        r=self.runflow('--max-iterations','2',scenario='batch-final-reject');self.assertEqual(r.returncode,1,r.stdout+r.stderr)
        state=self.result()[1]
        self.assertEqual(state['batches'][0]['status'],'accepted')
        self.assertEqual(state['batches'][0]['checks'][-1]['scope'],'batch')
        self.assertEqual(state['batches'][1]['status'],'needs_changes')
        self.assertEqual(state['batches'][1]['checks'][-1]['scope'],'feature')
        self.assertEqual(state['open_findings'][0]['role'],'spec-reviewer')
        self.assertNotIn('feature_acceptance',state)
    def test_changed_accepted_snapshot_requires_revalidation_before_next_tasks(self):
        self.two_tasks()
        r=self.runflow('--max-iterations','1',scenario='batches');self.assertEqual(r.returncode,1,r.stdout+r.stderr)
        id_,before=self.result();self.assertEqual(before['batches'][0]['status'],'accepted')
        self.put('app.py','external change')
        r=self.runflow('--resume',id_,'--max-iterations','2',scenario='batch-revalidate');self.assertEqual(r.returncode,1,r.stdout+r.stderr)
        state=self.result()[1];self.assertEqual(state['batches'][0],before['batches'][0])
        self.assertEqual(state['batches'][1]['tasks'],['T001'])
        self.assertEqual(state['batches'][1]['kind'],'revalidation')
        self.assertIn('[ ] T002',(self.root/'specs/001-example/tasks.md').read_text())
    def test_rehash_accepted_batch_requires_new_environment_revalidation(self):
        self.two_tasks()
        r=self.runflow('--max-iterations','1',scenario='batches');self.assertEqual(r.returncode,1,r.stdout+r.stderr)
        id_,before=self.result()
        self.config['timeout_seconds']=21;self.save_config()
        r=self.runflow('--resume',id_,'--rehash-configs');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        r=self.runflow('--resume',id_,'--max-iterations','2',scenario='batch-revalidate');self.assertEqual(r.returncode,1,r.stdout+r.stderr)
        state=self.result()[1];self.assertEqual(state['batches'][0],before['batches'][0])
        self.assertEqual(state['batches'][1]['kind'],'revalidation')
        self.assertEqual(state['batches'][1]['tasks'],['T001'])
    def test_legacy_resume_revalidates_without_inventing_acceptance(self):
        r=self.runflow('--max-iterations','1');self.assertEqual(r.returncode,1,r.stdout+r.stderr)
        id_,state=self.result();run=self.root/'.workflow'/id_
        for key in ('batches','current_batch','open_findings','feature_acceptance'):state.pop(key,None)
        flow.dump(run/'state.json',state)
        feedback=json.loads((run/'feedback.json').read_text())
        for report in feedback:
            if report.get('role')=='spec-reviewer': report['role']='qa-reviewer'
        flow.dump(run/'feedback.json',feedback)
        r=self.runflow('--resume',id_);self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        state=self.result()[1];self.assertEqual(len(state['batches']),1)
        self.assertEqual(state['batches'][0]['kind'],'revalidation')
        self.assertEqual(state['batches'][0]['tasks'],['T001'])
        self.assertEqual(state['batches'][0]['checks'][0]['execution'],2)
        for role in flow.REVIEWERS:
            resolved=state['batches'][0]['checks'][0]['reports'][role]['resolved_findings']
            self.assertEqual(len(resolved),1);self.assertTrue(resolved[0].startswith('LEGACY-'))
    def test_implementer_timeout_does_not_extend_reviews_or_gate(self):
        self.config['implementer_timeout_seconds']=7200
        self.save_config()
        self.put('specs/001-example/tasks.md','- [ ] T001 First\n- [ ] T002 Second\nBatch: T001 | First check\nBatch: T002 | Second check\n')
        self.commit()
        r=self.runflow('--one-batch','--debug',scenario='batches')
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        limits={}
        for path in (self.root/'.workflow/debug').glob('*/*-process.command.json'):
            trace=json.loads(path.read_text()); args=trace['argv']
            if '--agent' in args: limits[args[args.index('--agent')+1]]=trace['timeout']
            elif any(arg.endswith('/verify.py') for arg in args): limits['gate']=trace['timeout']
        self.assertEqual(limits,{'sdd-implementer':7200,'gate':20,**{'sdd-'+r:20 for r in flow.REVIEWERS}})
        self.config['implementer_timeout_seconds']=True
        self.save_config()
        self.assertIn('implementer_timeout_seconds',self.runflow('--doctor').stderr)

    def test_timeout_reason_is_saved(self):
        self.config['timeout_seconds']=1;self.save_config();self.commit()
        r=self.runflow(scenario='timeout');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        _,state=self.result();self.assertEqual(state['status'],'ERROR')
        self.assertIn('last_error',state)
        self.assertIn('Timed out after 1s',state['last_error'])
        self.assertIn('inspect logs and child processes',state['last_error'])
    def test_protection(self):
        r=self.runflow(scenario='mutate');self.assertEqual(r.returncode,2,r.stdout+r.stderr);self.assertEqual(self.result()[1]['status'],'PROTECTION_VIOLATION')
        self.assertIn('Protected files changed',self.result()[1]['last_error'])
    def test_blocked(self):
        r=self.runflow(scenario='blocked');self.assertEqual(r.returncode,3,r.stdout+r.stderr);self.assertEqual(self.result()[1]['status'],'SPEC_BLOCKED')
    def test_resume_after_bad_json(self):
        r=self.runflow(scenario='broken');self.assertEqual(r.returncode,2,r.stdout+r.stderr);id_,s=self.result();self.assertEqual(s['status'],'ERROR')
        self.assertIn('last_error',s)
        self.assertEqual(s['last_error'],'Malformed CLI JSONL; inspect raw log')
        r=self.runflow('--resume',id_);self.assertEqual(r.returncode,0,r.stdout+r.stderr);self.assertEqual(self.result()[1]['status'],'SUCCESS')
        self.assertNotIn('last_error',self.result()[1])
    def test_reviewer_write(self):
        r=self.runflow(scenario='modify-review');self.assertEqual(r.returncode,2,r.stdout+r.stderr);self.assertIn('modified the reviewed workspace',r.stderr)
    def test_checklist_gate(self):
        self.put('specs/001-example/checklists/requirements.md','- [ ] CHK001 pending');self.commit();r=self.runflow('--doctor');self.assertEqual(r.returncode,3,r.stdout+r.stderr)
    def test_doctor_checks_permissions_with_prefixed_version(self):
        self.env['FAKE_VERSION']='opencode v2.5.1'
        self.config['allow_template_fallback']=True;self.save_config()
        r=self.runflow('--doctor')
        self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertIn('V2 agent permissions mismatch',r.stderr)

    def test_v2_optin(self):
        self.env['FAKE_VERSION']='2.3.0'
        for role in ('implementer',*flow.REVIEWERS):self.put(f'.opencode/agents/sdd-{role}.md','---\npermissions: []\n---\nRole\n')
        self.commit();r=self.runflow('--doctor');self.assertEqual(r.returncode,2,r.stdout+r.stderr);self.assertIn('lacks --command',r.stderr)
        self.config['allow_template_fallback']=True;self.save_config();self.commit();r=self.runflow();self.assertEqual(r.returncode,0,r.stdout+r.stderr)
    def test_empty_gate(self):
        self.config['gate_commands']=[];self.save_config();self.commit();r=self.runflow('--doctor');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
    def test_smoke(self):
        self.config['models']={'qa-reviewer':'fixture/old','spec-reviewer':'fixture/spec'};self.save_config()
        r=self.runflow('--smoke','--debug');self.assertEqual(r.returncode,0,r.stdout+r.stderr);self.assertIn('SMOKE PASS',r.stdout);self.assertEqual((self.root/'app.py').read_text(),'initial')
        self.assertTrue(list((self.root/'.workflow/debug').glob('*/events.log')))
        self.assertIn('SMOKE spec-reviewer-request-changes: PASS',r.stdout)
        self.assertIn('SMOKE spec-reviewer model=fixture/spec',r.stdout)
        self.assertNotIn('SMOKE qa-reviewer',r.stdout)
        self.assertEqual(len(list((self.root/'.workflow/smoke').glob('*/spec-reviewer-request-changes.stdout'))),1)
        self.assertFalse(list((self.root/'.workflow').glob('*/state.json')))
    def test_smoke_rejects_invalid_spec_request_changes(self):
        for scenario,error in (
            ('smoke-rejection-missing-schema','Missing reviewer fields: batch, finding_ids, resolved_findings'),
            ('smoke-rejection-foreign-batch','Reviewer batch mismatch'),
            ('smoke-rejection-foreign-closure','Unknown resolved finding'),
        ):
            with self.subTest(scenario=scenario):
                r=self.runflow('--smoke',scenario=scenario)
                self.assertEqual(r.returncode,2,r.stdout+r.stderr)
                self.assertIn('Smoke spec-reviewer-request-changes: '+error,r.stderr)
                self.assertNotIn('SMOKE PASS',r.stdout)
        self.assertFalse(list((self.root/'.workflow').glob('*/state.json')))
    def test_smoke_implementer_does_not_require_claiming_completed_work(self):
        r=self.runflow('--smoke',scenario='smoke-implementer-honest')
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        self.assertIn('SMOKE implementer: PASS',r.stdout)
        self.assertIn('SMOKE spec-reviewer-request-changes: PASS',r.stdout)
        command,=list((self.root/'.workflow/smoke').glob('*/implementer.command.json'))
        prompt=json.loads(command.read_text())['argv'][-1]
        self.assertIn('Synthetic unfinished implementation',prompt)
        self.assertNotIn('"IMPLEMENTED"',prompt)
    def test_smoke_rejects_legacy_reviewer_response(self):
        r=self.runflow('--smoke',scenario='smoke-missing-schema')
        self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertIn('spec-reviewer',r.stderr)
        self.assertIn('Missing reviewer fields: batch, finding_ids, resolved_findings',r.stderr)
        self.assertFalse(list((self.root/'.workflow').glob('*/state.json')))
    def test_legacy_reviewer_profile_stops_doctor_and_resume_before_agents(self):
        r=self.runflow('--max-iterations','1');self.assertEqual(r.returncode,1,r.stdout+r.stderr)
        id_,_=self.result();run=self.root/'.workflow'/id_
        saved={p.name:p.read_bytes() for p in run.iterdir() if p.is_file()}
        name='.opencode/agents/sdd-spec-reviewer.md'
        self.put(name,(self.root/name).read_text()+'Последняя строка — один JSON; поля только verdict, summary, findings, кроме question для HITL:\n')
        for args in (('--doctor',),('--resume',id_)):
            r=self.runflow(*args);self.assertEqual(r.returncode,2,r.stdout+r.stderr)
            self.assertIn('Legacy reviewer report format: '+name,r.stderr)
        self.assertEqual({p.name:p.read_bytes() for p in run.iterdir() if p.is_file()},saved)
    def test_missing_reviewer_fields_reported_together_and_valid_retry_records_findings(self):
        r=self.runflow('--max-iterations','1',scenario='protocol-missing-fields')
        self.assertEqual(r.returncode,1,r.stdout+r.stderr)
        self.assertIn('Missing reviewer fields: batch, finding_ids, resolved_findings',r.stdout)
        _,state=self.result()
        check=state['current_batch']['checks'][-1]
        self.assertEqual(check['status'],'needs_changes')
        self.assertEqual([p['status'] for p in check['protocol_attempts']['spec-reviewer']],['rejected','valid'])
        self.assertEqual([(f['role'],f['id']) for f in state['open_findings'] if f['role']=='spec-reviewer'],[('spec-reviewer','SPEC-001')])
    def test_provider_resume(self):
        self.config['provider_retry_limit']=1;self.save_config();self.commit()
        r=self.runflow(scenario='provider');self.assertEqual(r.returncode,4,r.stdout+r.stderr);id_,s=self.result();self.assertEqual((s['status'],s['attempt']),('PROVIDER_ERROR',0))
        run=self.root/'.workflow'/id_
        self.assertEqual(len(list(run.glob('*-code-reviewer-*.command.json'))),2)
        self.assertTrue(list(run.glob('*-code-reviewer-*-p002.command.json')))
        self.assertEqual(len(s['provider_retries']),1)
        r=self.runflow('--resume',id_);self.assertEqual(r.returncode,0,r.stdout+r.stderr);self.assertEqual(self.result()[1]['status'],'SUCCESS')
        logs=list((self.root/'.workflow'/id_).glob('*-implementer-*.stdout'));self.assertGreaterEqual(len(logs),2)
    def test_provider_retry_recovers_reviewer_without_restart(self):
        self.config['provider_retry_limit']=1;self.save_config();self.commit()
        r=self.runflow(scenario='provider-once-review');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        id_,state=self.result();run=self.root/'.workflow'/id_
        self.assertEqual(state['status'],'SUCCESS');self.assertEqual(len(state['provider_retries']),1)
        self.assertTrue(list(run.glob('*-code-reviewer-*-p002.command.json')))
    def test_implementer_provider_retry_only_before_tool_use(self):
        self.config['provider_retry_limit']=1;self.save_config();self.commit()
        r=self.runflow(scenario='provider-once-implementer');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        id_,state=self.result();self.assertEqual(len(state['provider_retries']),1)
        self.assertTrue(list((self.root/'.workflow'/id_).glob('*-implementer-*-p002.command.json')))
    def test_implementer_error_after_tool_use_is_not_retried(self):
        self.config['provider_retry_limit']=2;self.save_config();self.commit()
        r=self.runflow(scenario='provider-tools-then-error');self.assertEqual(r.returncode,4,r.stdout+r.stderr)
        id_,state=self.result();self.assertEqual((state['status'],state['attempt']),('PROVIDER_ERROR',0))
        self.assertNotIn('provider_retries',state)
        self.assertEqual(len(list((self.root/'.workflow'/id_).glob('*-implementer-*.command.json'))),1)
    def test_limit(self):
        r=self.runflow('--max-iterations','1');self.assertEqual(r.returncode,1,r.stdout+r.stderr);id_,s=self.result();self.assertEqual(s['status'],'ITERATION_LIMIT');r=self.runflow('--resume',id_,'--max-iterations','3');self.assertEqual(r.returncode,0,r.stdout+r.stderr)

    def test_batch_attempt_limit_stops_for_spec_decision(self):
        self.config['max_batch_attempts']=2;self.save_config();self.commit()
        r=self.runflow(scenario='batch-never')
        self.assertEqual(r.returncode,3,r.stdout+r.stderr)
        id_,state=self.result()
        self.assertEqual((state['status'],state['attempt']),('SPEC_BLOCKED',2))
        self.assertEqual(len(state['current_batch']['attempts']),2)
        self.assertIn('max_batch_attempts=2',state['last_error'])
        self.assertEqual(len(list((self.root/'.workflow'/id_).glob('*-implementer-*.command.json'))),2)

    def test_reviewers_run_in_parallel(self):
        self.config['reviewer_concurrency']=3;self.save_config();self.commit()
        r=self.runflow(scenario='parallel-review')
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        id_,state=self.result();self.assertEqual(state['status'],'SUCCESS')
        run=self.root/'.workflow'/id_
        self.assertEqual(len(list(run.glob('parallel-*'))),3)
        for role in flow.REVIEWERS:
            self.assertEqual(json.loads((run/f'001-{role}-e001-h001.json').read_text())['verdict'],'APPROVED')

    def test_parallel_review_falls_back_for_invalid_report(self):
        self.config['reviewer_concurrency']=3;self.save_config();self.commit()
        r=self.runflow(scenario='parallel-review-fallback')
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        id_,state=self.result();self.assertEqual(state['status'],'SUCCESS')
        run=self.root/'.workflow'/id_
        self.assertTrue((run/'fallback-code').is_file())
        self.assertTrue((run/'001-code-reviewer-e001-h001-r002.command.json').is_file())

    def test_parallel_review_detects_workspace_change(self):
        self.config['reviewer_concurrency']=3;self.save_config();self.commit()
        r=self.runflow(scenario='parallel-review-modify')
        self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertEqual(self.result()[1]['status'],'PROTECTION_VIOLATION')

    def rehash_checkpoint(self):
        r=self.runflow('--max-iterations','1');self.assertEqual(r.returncode,1,r.stdout+r.stderr)
        id_,state=self.result();run=self.root/'.workflow'/id_
        state['reviewed_workspace']='old-approval';flow.dump(run/'state.json',state)
        return id_,run,state
    def test_rehash_old_qa_owner_then_spec_closes_original_id(self):
        id_,run,state=self.rehash_checkpoint()
        issue=state['open_findings'][-1]
        issue.update(role='qa-reviewer',id='QA-42')
        batch=state['current_batch']=state['batches'][-1]
        reports=batch['checks'][-1]['reports']
        reports['qa-reviewer']=reports.pop('spec-reviewer')
        reports['qa-reviewer']['finding_ids']=['QA-42']
        flow.dump(run/'state.json',state)
        self.config['timeout_seconds']=21;self.save_config()
        r=self.runflow('--resume',id_,'--rehash-configs')
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        r=self.runflow('--resume',id_)
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        after=self.result()[1]
        self.assertEqual(after['batches'][0]['checks'][0]['reports'],reports)
        self.assertFalse(after['open_findings'])
        final=after['feature_acceptance']['reports']
        self.assertEqual(set(final),{'code-reviewer','security-reviewer','spec-reviewer'})
        self.assertEqual(final['spec-reviewer']['resolved_findings'],['QA-42'])
        cmd=json.loads((run/'002-spec-reviewer-e002-h001.command.json').read_text())
        prompt=cmd['argv'][-1]
        self.assertIn('FR-',prompt);self.assertIn('SC-',prompt)
        context=json.loads(prompt.split('Batch protocol context: ')[-1].splitlines()[0])
        self.assertEqual(context['own_open_findings'],[{**issue,'role':'spec-reviewer'}])

    def test_rehash_configs_then_resume_with_fresh_reviews(self):
        id_,run,state=self.rehash_checkpoint()
        self.config['timeout_seconds']=21;self.save_config()
        for name in ('implement.py','verify.py'):
            path=self.root/'automation/speckit'/name;path.write_text(path.read_text()+'\n# Approved workflow update\n')
        self.put('automation/speckit/test_workflow.py','# Updated tests\n')
        self.put('automation/speckit/config.example.json','{}\n')
        for role in ('implementer',*flow.REVIEWERS):
            path=self.root/f'.opencode/agents/sdd-{role}.md';path.write_text(path.read_text()+'\nApproved prompt update\n')
        logs={p.relative_to(run):p.read_bytes() for p in run.rglob('*') if p.is_file()}
        r=self.runflow('--resume',id_);self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertIn('Cannot resume',r.stderr)
        r=self.runflow('--resume',id_,'--rehash-configs');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        self.assertIn('No agents invoked',r.stdout)
        after=self.result()[1]
        for key in ('attempt','execution','status','stagnant','previous_workspace'):
            self.assertEqual(after[key],state[key],key)
        self.assertFalse(after['implemented']);self.assertNotIn('reviewed_workspace',after)
        history=after['baseline_history'];self.assertEqual(len(history),1)
        changes=history[0]['changes'];self.assertEqual(len(changes),9)
        self.assertIn('at',history[0]);self.assertEqual(history[0]['execution'],state['execution'])
        for path,change in changes.items():
            self.assertEqual(change['before'],state['baseline'].get(path))
            self.assertEqual(change['after'],flow.file_hash(self.root/path))
            self.assertEqual(after['baseline'][path],change['after'])
            self.assertIn(path,r.stdout)
        for path,content in logs.items():
            if str(path)!='state.json':self.assertEqual((run/path).read_bytes(),content,str(path))
        self.assertEqual(set(logs),{p.relative_to(run) for p in run.rglob('*') if p.is_file()})
        r=self.runflow('--resume',id_);self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        self.assertEqual(self.result()[1]['status'],'SUCCESS')
        self.assertTrue((run/'002-gate-e002.stdout').is_file())
        for role in flow.REVIEWERS:
            self.assertEqual(json.loads((run/f'002-{role}-e002-h001.json').read_text())['verdict'],'APPROVED')
    def test_rehash_no_changes_is_a_noop(self):
        id_,run,_=self.rehash_checkpoint();before=(run/'state.json').read_bytes()
        r=self.runflow('--resume',id_,'--rehash-configs');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        self.assertIn('No baseline changes',r.stdout);self.assertEqual((run/'state.json').read_bytes(),before)
    def test_rehash_refuses_mixed_protected_changes(self):
        id_,run,_=self.rehash_checkpoint();before=(run/'state.json').read_bytes()
        self.config['timeout_seconds']=21;self.save_config()
        names=('specs/001-example/spec.md','specs/001-example/plan.md','specs/001-example/tasks.md',
               '.specify/memory/constitution.md','.opencode/commands/speckit.implement.md','.gitignore')
        for name in names:
            path=self.root/name;original=path.read_bytes();path.write_bytes(original+b'\nUnapproved change\n')
            try:
                with self.subTest(path=name):
                    r=self.runflow('--resume',id_,'--rehash-configs');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
                    self.assertIn(name,r.stderr);self.assertEqual((run/'state.json').read_bytes(),before)
            finally:path.write_bytes(original)
    def test_rehash_refuses_unknown_workflow_files_and_deleted_files(self):
        id_,run,_=self.rehash_checkpoint();before=(run/'state.json').read_bytes()
        path=self.put('automation/speckit/custom.py','# Not on the allowlist\n')
        r=self.runflow('--resume',id_,'--rehash-configs');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertIn('automation/speckit/custom.py',r.stderr);self.assertEqual((run/'state.json').read_bytes(),before)
        path.unlink();path=self.root/'automation/speckit/verify.py';path.unlink()
        r=self.runflow('--resume',id_,'--rehash-configs');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertIn('automation/speckit/verify.py',r.stderr);self.assertEqual((run/'state.json').read_bytes(),before)
    def test_rehash_refuses_head_change(self):
        id_,run,_=self.rehash_checkpoint();before=(run/'state.json').read_bytes()
        self.git('commit','--allow-empty','-qm','New HEAD')
        r=self.runflow('--resume',id_,'--rehash-configs');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertIn('<HEAD>',r.stderr);self.assertEqual((run/'state.json').read_bytes(),before)
    def test_rehash_refuses_index_and_branch_changes(self):
        id_,run,_=self.rehash_checkpoint();before=(run/'state.json').read_bytes()
        self.git('add','app.py')
        r=self.runflow('--resume',id_,'--rehash-configs');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertIn('<INDEX>',r.stderr);self.assertEqual((run/'state.json').read_bytes(),before)
        self.git('branch','-m','another-feature')
        r=self.runflow('--resume',id_,'--rehash-configs');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertIn('<BRANCH>',r.stderr);self.assertEqual((run/'state.json').read_bytes(),before)
    def test_rehash_refuses_terminal_and_paused_runs(self):
        id_,run,state=self.rehash_checkpoint()
        self.config['timeout_seconds']=21;self.save_config()
        for status in ('SUCCESS','SPEC_BLOCKED','PROTECTION_VIOLATION','WAITING_FOR_HUMAN'):
            state['status']=status;flow.dump(run/'state.json',state);before=(run/'state.json').read_bytes()
            with self.subTest(status=status):
                r=self.runflow('--resume',id_,'--rehash-configs');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
                self.assertEqual((run/'state.json').read_bytes(),before)
        state['status']='ERROR';flow.dump(run/'state.json',state);before=(run/'state.json').read_bytes()
        self.put(f'.workflow/{id_}/questions/Q001.json',json.dumps({'answer':None}))
        r=self.runflow('--resume',id_,'--rehash-configs');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertEqual((run/'state.json').read_bytes(),before)
    def test_rehash_accepts_commit_of_the_accepted_snapshot(self):
        id_,run,state=self.rehash_checkpoint()
        state['batches'].append({'id':'B002','kind':'implementation','tasks':[],'criteria':[],'status':'working','attempts':[],'checks':[]})
        state['current_batch']=state['batches'][-1];flow.dump(run/'state.json',state)
        self.git('add','.');self.git('commit','-qm','Accepted batch')
        self.config['timeout_seconds']=21;self.save_config()
        r=self.runflow('--resume',id_,'--rehash-configs');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        updated=json.loads((run/'state.json').read_text())
        self.assertEqual(updated['baseline']['<HEAD>'],self.git('rev-parse','HEAD').decode().strip())
    def test_rehash_accepts_paused_run_with_all_questions_answered(self):
        id_,run,state=self.rehash_checkpoint()
        self.config['timeout_seconds']=21;self.save_config()
        with patch.object(flow,'ROOT',self.root): pause=flow.workspace()
        state.update(status='WAITING_FOR_HUMAN',pause_workspace=pause);flow.dump(run/'state.json',state)
        self.put(f'.workflow/{id_}/questions/Q001.json',json.dumps({'id':'Q001','answer':'approve'}))
        r=self.runflow('--resume',id_,'--rehash-configs');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        updated=json.loads((run/'state.json').read_text())
        self.assertEqual(updated['status'],'WAITING_FOR_HUMAN');self.assertFalse(updated['implemented'])
    def test_answer_is_recorded_while_baseline_differs(self):
        id_,run,state=self.rehash_checkpoint()
        self.config['timeout_seconds']=21;self.save_config()
        with patch.object(flow,'ROOT',self.root): pause=flow.workspace()
        state.update(status='WAITING_FOR_HUMAN',pause_workspace=pause);flow.dump(run/'state.json',state)
        q={'id':'Q001','role':'implementer','kind':'NEEDS_INPUT','text':'Which database?','options':[],'action':'','answer':None,'iteration':1,'workspace_revision':pause}
        self.put(f'.workflow/{id_}/questions/Q001.json',json.dumps(q))
        r=self.runflow('--resume',id_,'--answer','Q001',input_text='local\n');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        self.assertEqual(json.loads((run/'questions/Q001.json').read_text())['answer'],'local')
        r=self.runflow('--resume',id_,'--rehash-configs');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
    def test_rehash_requires_resume_and_standalone_mode(self):
        id_,run,_=self.rehash_checkpoint();before=(run/'state.json').read_bytes()
        for args in (('--rehash-configs',),('--resume',id_,'--rehash-configs','--doctor'),
                     ('--resume',id_,'--rehash-configs','--smoke'),('--resume',id_,'--rehash-configs','--list-questions'),
                     ('--resume',id_,'--rehash-configs','--answer','Q001'),
                     ('--resume',id_,'--rehash-configs','--max-iterations','24')):
            with self.subTest(args=args):
                r=self.runflow(*args);self.assertEqual(r.returncode,2,r.stdout+r.stderr)
                self.assertEqual((run/'state.json').read_bytes(),before)
    def test_rehash_obeys_checkout_lock(self):
        import fcntl
        id_,run,_=self.rehash_checkpoint();before=(run/'state.json').read_bytes()
        self.config['timeout_seconds']=21;self.save_config()
        with (self.root/'.workflow/lock').open('a') as lock:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
            r=self.runflow('--resume',id_,'--rehash-configs')
        self.assertEqual(r.returncode,2,r.stdout+r.stderr);self.assertIn('Another workflow',r.stderr)
        self.assertEqual((run/'state.json').read_bytes(),before)
    def test_rehash_refuses_symlinks_and_bad_preflight(self):
        id_,run,_=self.rehash_checkpoint();before=(run/'state.json').read_bytes()
        path=self.root/'.opencode/agents/sdd-code-reviewer.md';path.unlink();path.symlink_to(self.root/'app.py')
        r=self.runflow('--resume',id_,'--rehash-configs');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertIn('Symlink',r.stderr);self.assertEqual((run/'state.json').read_bytes(),before)
        path.unlink();self.put('.opencode/agents/sdd-code-reviewer.md','---\npermission:\n  edit: deny\n---\nRole\n')
        self.config['gate_commands']=[];self.save_config()
        r=self.runflow('--resume',id_,'--rehash-configs');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertIn('gate_commands',r.stderr);self.assertEqual((run/'state.json').read_bytes(),before)
    def test_rehash_cannot_remove_custom_protection(self):
        self.config['protected_paths']=['docs/approved.txt'];self.save_config()
        self.put('docs/approved.txt','Approved document');self.commit()
        id_,run,_=self.rehash_checkpoint();before=(run/'state.json').read_bytes()
        self.config['protected_paths']=[];self.save_config()
        r=self.runflow('--resume',id_,'--rehash-configs');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertIn('docs/approved.txt',r.stderr);self.assertEqual((run/'state.json').read_bytes(),before)
    def test_rehash_keeps_history_across_updates_and_without_shell_consent(self):
        id_,run,_=self.rehash_checkpoint()
        self.config['timeout_seconds']=21;self.save_config()
        r=self.runflow('--resume',id_,'--rehash-configs');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        first=self.result()[1]['baseline_history'][0]
        self.config['allow_shell_execution']=False;self.save_config()
        r=self.runflow('--resume',id_,'--rehash-configs');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        history=self.result()[1]['baseline_history'];self.assertEqual(len(history),2);self.assertEqual(history[0],first)
        self.assertEqual(history[1]['changes']['automation/speckit/config.json']['before'],first['changes']['automation/speckit/config.json']['after'])
        self.assertEqual(len(list(run.glob('*-implementer-*.command.json'))),1)
        r=self.runflow('--resume',id_);self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertIn('allow_shell_execution=true',r.stderr)
    def test_rehash_does_not_commit_a_preflight_mutation(self):
        id_,run,_=self.rehash_checkpoint();before=(run/'state.json').read_bytes()
        self.config['timeout_seconds']=21;self.save_config()
        code=self.fake.read_text().replace("if args==['--version']:","if args==['--version']:\n p=root/'automation/speckit/config.json'; c=json.loads(p.read_text()); c['timeout_seconds']=22; p.write_text(json.dumps(c));")
        self.fake.write_text(code)
        r=self.runflow('--resume',id_,'--rehash-configs');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertIn('Preflight changed protected files',r.stderr);self.assertEqual((run/'state.json').read_bytes(),before)
    def test_rehash_state_write_failure_leaves_previous_baseline(self):
        id_,run,_=self.rehash_checkpoint();before=(run/'state.json').read_bytes()
        self.config['timeout_seconds']=21;self.save_config()
        temporary=run/'state.json.tmp';temporary.mkdir()
        r=self.runflow('--resume',id_,'--rehash-configs');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertEqual((run/'state.json').read_bytes(),before)
        temporary.rmdir();temporary.symlink_to(self.root/'app.py');app=(self.root/'app.py').read_bytes()
        r=self.runflow('--resume',id_,'--rehash-configs');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        self.assertIn('Unsafe path',r.stderr);self.assertEqual((run/'state.json').read_bytes(),before)
        self.assertEqual((self.root/'app.py').read_bytes(),app)
    def test_rehash_does_not_disable_future_protection(self):
        id_,run,state=self.rehash_checkpoint()
        self.config['timeout_seconds']=21;self.save_config()
        r=self.runflow('--resume',id_,'--rehash-configs');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        r=self.runflow('--resume',id_,scenario='mutate');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        after=self.result()[1];self.assertEqual(after['status'],'PROTECTION_VIOLATION')
        self.assertEqual(after['baseline']['specs/001-example/spec.md'],state['baseline']['specs/001-example/spec.md'])
        self.assertIn('Protected files changed',after['last_error'])
    def test_rehash_requires_matching_feature(self):
        id_,run,_=self.rehash_checkpoint();before=(run/'state.json').read_bytes()
        r=self.runflow('--resume',id_,'--rehash-configs','--feature','specs/002-other')
        self.assertEqual(r.returncode,2,r.stdout+r.stderr);self.assertIn('Feature does not match run',r.stderr)
        self.assertEqual((run/'state.json').read_bytes(),before)

    def runflow_interactive(self,scenario,answer):
        import pty
        master,slave=pty.openpty()
        try:
            os.write(master,answer)
            proc=subprocess.Popen([sys.executable,'automation/speckit/implement.py','--feature','specs/001-example','--interactive'],cwd=self.root,env={**self.env,'SCENARIO':scenario},stdin=slave,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
            try: out,err=proc.communicate(timeout=90)
            finally:
                if proc.poll() is None: proc.kill();proc.wait()
            return proc.returncode,out+err
        finally: os.close(master);os.close(slave)
    def test_hitl_interactive(self):
        rc,output=self.runflow_interactive('hitl-input',b'2\n')
        self.assertEqual(rc,0,output);id_,state=self.result();self.assertEqual(state['attempt'],2)
        q=json.loads((self.root/'.workflow'/id_/'questions/Q001.json').read_text());self.assertEqual(q['answer'],'Docker')
    def test_missing_verdict_retry_budget_survives_hitl_turn(self):
        rc,output=self.runflow_interactive('verdict-hitl',b'1\n');self.assertEqual(rc,2,output)
        id_,state=self.result();run=self.root/'.workflow'/id_
        self.assertEqual(json.loads((run/'questions/Q001.json').read_text())['answer'],'local')
        self.assertEqual(len(list(run.glob('*-security-reviewer-*.stdout'))),3)
        self.assertEqual(len(list(run.glob('*-security-reviewer-*-v002.stdout'))),1)
        self.assertIn('001-security-reviewer-e001-h002.stdout',output)
        self.assertEqual(state['status'],'ERROR')
    def test_hitl_defer_resume(self):
        r=self.runflow('--non-interactive',scenario='hitl-input');self.assertEqual(r.returncode,5,r.stdout+r.stderr)
        id_,state=self.result();self.assertEqual((state['status'],state['attempt']),('WAITING_FOR_HUMAN',0))
        r=self.runflow('--resume',id_,'--non-interactive',scenario='hitl-input');self.assertEqual(r.returncode,5,r.stdout+r.stderr);self.assertEqual(self.result()[1]['attempt'],0)
        r=self.runflow('--resume',id_,'--answer','Q001',input_text='2\n');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        q=json.loads((self.root/'.workflow'/id_/'questions/Q001.json').read_text());self.assertEqual(q['answer'],'Docker')
        r=self.runflow('--resume',id_,scenario='hitl-input');self.assertEqual(r.returncode,0,r.stdout+r.stderr);self.assertEqual(self.result()[1]['attempt'],2)
        r=self.runflow('--resume',id_,'--list-questions');self.assertEqual(r.returncode,0,r.stdout+r.stderr);self.assertIn('ANSWERED',r.stdout)
    def test_hitl_approval_denied(self):
        r=self.runflow('--non-interactive',scenario='hitl-approval');self.assertEqual(r.returncode,5,r.stdout+r.stderr);id_,_=self.result()
        r=self.runflow('--resume',id_,'--answer','Q001',input_text='yes\n');self.assertEqual(r.returncode,2,r.stdout+r.stderr)
        r=self.runflow('--resume',id_,'--answer','Q001',input_text='deny\n');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        r=self.runflow('--resume',id_,scenario='hitl-approval');self.assertEqual(r.returncode,3,r.stdout+r.stderr);self.assertEqual(self.result()[1]['status'],'SPEC_BLOCKED')
    def test_hitl_reviewer(self):
        r=self.runflow('--non-interactive',scenario='hitl-review');self.assertEqual(r.returncode,5,r.stdout+r.stderr);id_,_=self.result()
        r=self.runflow('--resume',id_,'--answer','Q001',input_text='Docker\n');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        r=self.runflow('--resume',id_,scenario='hitl-review');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
    def test_hitl_repeated(self):
        r=self.runflow('--non-interactive',scenario='hitl-repeat');self.assertEqual(r.returncode,5,r.stdout+r.stderr);id_,_=self.result()
        r=self.runflow('--resume',id_,'--answer','Q001',input_text='Docker');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        r=self.runflow('--resume',id_,scenario='hitl-repeat');self.assertEqual(r.returncode,2,r.stdout+r.stderr);self.assertIn('repeated an answered question',r.stderr)
    def test_hitl_tamper(self):
        r=self.runflow('--non-interactive',scenario='hitl-tamper');self.assertEqual(r.returncode,5,r.stdout+r.stderr);id_,_=self.result()
        r=self.runflow('--resume',id_,'--answer','Q001',input_text='Docker');self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        r=self.runflow('--resume',id_,scenario='hitl-tamper');self.assertEqual(r.returncode,2,r.stdout+r.stderr);self.assertEqual(self.result()[1]['status'],'PROTECTION_VIOLATION')

if __name__=='__main__':unittest.main(verbosity=2)
