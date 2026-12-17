#!/usr/bin/env python3
"""Installer test on a temporary Git repository, no API requests."""
import json, subprocess, sys, tempfile, unittest
from pathlib import Path
import setup as installer

SETUP=Path(__file__).resolve().with_name('setup.py')
sys.path.insert(0,str(SETUP.parent/'automation'))
import implement as workflow

class PromptContractTest(unittest.TestCase):
    def test_spec_reviewer_covers_requirements_and_test_quality(self):
        self.assertEqual(workflow.REVIEWERS,('code-reviewer','security-reviewer','spec-reviewer'))
        for major in (1,2):
            header,body=installer.agent_text('spec-reviewer',major).split('\n---\n',1)
            self.assertNotIn('shell',header)
            self.assertNotIn('bash',header)
            for requirement in ('constitution','contracts','spec.md','plan.md','tasks.md','FR-','SC-',
                                'scope=batch','scope=feature','SPEC_BLOCKED','SPEC-','[X]','Ноль выбранных тестов'):
                self.assertIn(requirement,body)

    def test_only_implementer_gets_stdout_three_way_comparison(self):
        for major in (1,2):
            with self.subTest(major=major):
                header,body=installer.agent_text('implementer',major).split('\n---\n',1)
                rule='"git merge-file -p --zdiff3 -- *"'
                self.assertIn(rule+(': allow' if major==1 else '\n    effect: allow'),header)
                self.assertGreater(header.index(rule),header.index('"git merge*"'))
                self.assertIn('git merge-file -p --zdiff3 --',body)
                self.assertIn('не дублируй',body)
                for role in workflow.REVIEWERS:
                    self.assertNotIn(rule,installer.agent_text(role,major))

    def test_batch_and_evidence_contract_is_shared_with_runner(self):
        contract=workflow.IMPLEMENTATION_CONTRACT
        for major in (1,2):
            text=installer.agent_text('implementer',major)
            self.assertEqual(text.count(contract),1)
        for requirement in ('Один вызов — один батч','Done When','RED','GREEN','pipefail','exit code','схем','каждый критерий','наблюдаемую фазу'):
            self.assertIn(requirement,contract)
        for requirement in ('Первичная приёмка','REQUEST_CHANGES','gate_exit','не переходи к следующему батчу',
                            'переводы','не независимая приёмка','трёх ревьюеров','снимка кода',
                            'Не повторяй первичную приёмку','коммит принятого батча','поле commit','повторить тот же вызов'):
            self.assertIn(requirement,contract)
        for role in workflow.REVIEWERS:
            self.assertNotIn(contract,installer.agent_text(role,2))

    def test_batch_review_contract_is_shared_with_runner(self):
        contract=workflow.REVIEW_CONTRACT
        for role in workflow.REVIEWERS:
            for major in (1,2):
                with self.subTest(role=role,major=major):
                    self.assertEqual(installer.agent_text(role,major).count(contract),1)
        for requirement in ('feature целиком','текущий батч','будущих задач','не основание для REQUEST_CHANGES',
                            'новый достижимый путь','сценарий','APPROVED','не приёмка всей feature',
                            'ID батча','каждый критерий','снимка кода','[X]','Quality Gate'):
            self.assertIn(requirement,contract)
        self.assertNotIn(contract,installer.agent_text('implementer',2))

    def test_machine_batch_protocol_is_injected_and_installed(self):
        for role in installer.ROLES:
            contract=workflow.IMPLEMENTATION_CONTRACT if role=='implementer' else workflow.REVIEW_CONTRACT
            for word in ('batch','criteria' if role=='implementer' else 'resolved_findings','runner'):
                self.assertIn(word,contract)
            if role!='implementer':
                self.assertIn('finding_ids',contract)
                self.assertIn('scope=feature',contract)
            for major in (1,2):
                body=installer.agent_text(role,major).split('\n---\n',1)[1]
                self.assertNotIn('поля только verdict, summary, findings, кроме question',body)
                examples=[json.loads(line) for line in body.splitlines() if line.startswith('{')]
                normal=next(r for r in examples if r['verdict'] not in workflow.HUMAN_VERDICTS)
                self.assertIn('batch',normal)
                if role=='implementer':
                    completed=[r for r in examples if r['verdict']=='IMPLEMENTED']
                    self.assertEqual({('batch' in r) for r in completed},{False,True})

    def test_finding_ownership_deferral_and_correction_contract(self):
        for word in ('own_open_findings','other_findings','new_finding_prefix','deferred_findings',
                     'Review protocol correction','scope=feature','не закрыто'):
            self.assertIn(word,workflow.REVIEW_CONTRACT)
        self.assertIn('deferral',workflow.IMPLEMENTATION_CONTRACT)
        for role in workflow.REVIEWERS:
            for major in (1,2):
                body=installer.agent_text(role,major).split('\n---\n',1)[1]
                normal=next(json.loads(line) for line in body.splitlines() if line.startswith('{') and 'APPROVED' in line)
                self.assertEqual(normal['deferred_findings'],[])

    def test_reviewers_read_large_artifacts_only_by_grep_or_window(self):
        requirements=('state.json','feedback.json','quality-gate.txt','*.stdout',
                      'grep','offset','limit','160','целиком')
        for requirement in requirements: self.assertIn(requirement,workflow.REVIEW_CONTRACT)
        for role in workflow.REVIEWERS:
            for major in (1,2):
                with self.subTest(role=role,major=major):
                    body=installer.agent_text(role,major).split('\n---\n',1)[1]
                    for requirement in requirements: self.assertIn(requirement,body)
        self.assertNotIn('не более 160 строк',installer.agent_text('implementer',2))

    def test_spec_ambiguity_is_escalated_instead_of_fixed_by_example(self):
        contract=workflow.REVIEW_CONTRACT
        for requirement in ('Неоднозначность требований','SPEC_BLOCKED','не открывай новый ID','входной фразой'):
            self.assertIn(requirement,contract)
        self.assertIn('не добавляй эвристику',workflow.IMPLEMENTATION_CONTRACT)
        for role in workflow.REVIEWERS:
            for major in (1,2):
                with self.subTest(role=role,major=major):
                    self.assertIn('Неоднозначность требований',installer.agent_text(role,major))
        self.assertNotIn('Неоднозначность требований',installer.agent_text('implementer',2))

    def test_generated_prompts_have_scoped_feedback_and_valid_examples(self):
        for role in installer.ROLES:
            for major in (1,2):
                with self.subTest(role=role,major=major):
                    text=installer.agent_text(role,major)
                    body=text.split('\n---\n',1)[1]
                    self.assertIn('feature целиком',body)
                    self.assertNotIn('/usr/lib/rust-1.92/bin',body)
                    if role=='implementer':
                        self.assertIn('Работай батчами',body)
                        self.assertIn('CONTINUE',body)
                    self.assertIn('.workflow/<RUN_ID>/feedback.json',body)
                    self.assertEqual(body.count(installer.HITL_MARKER),1)
                    normal='IMPLEMENTED' if role=='implementer' else 'APPROVED'
                    allowed=({'IMPLEMENTED','CONTINUE','SPEC_BLOCKED'} if role=='implementer'
                             else {'APPROVED','REQUEST_CHANGES','SPEC_BLOCKED'})|workflow.HUMAN_VERDICTS
                    examples=[json.loads(line) for line in body.splitlines() if line.startswith('{')]
                    self.assertEqual({r['verdict'] for r in examples},{normal,'NEEDS_INPUT'})
                    for report in examples:
                        self.assertLessEqual(set(report),{'verdict','summary','findings','question','batch','commit','finding_ids','resolved_findings','deferred_findings'})
                        event=json.dumps({'type':'text','part':{'text':json.dumps(report)}})
                        self.assertEqual(workflow.parse_response(event,allowed),report)

    def test_role_verdicts_and_invalid_hitl_reports(self):
        for role in installer.ROLES:
            dev=role=='implementer'
            allowed=({'IMPLEMENTED','CONTINUE','SPEC_BLOCKED'} if dev
                     else {'APPROVED','REQUEST_CHANGES','SPEC_BLOCKED'})|workflow.HUMAN_VERDICTS
            normal='IMPLEMENTED' if dev else 'APPROVED'
            def parse(report):
                event=json.dumps({'type':'text','part':{'text':json.dumps(report)}})
                return workflow.parse_response(event,allowed)
            for verdict in allowed:
                report={'verdict':verdict,'summary':'Contract check',
                        'findings':[] if verdict==normal else ['Concrete issue']}
                if verdict in workflow.HUMAN_VERDICTS:
                    report['question']={'text':'Which test environment?','options':[],
                                        'action':'Use the local test environment' if verdict=='NEEDS_APPROVAL' else ''}
                with self.subTest(role=role,verdict=verdict):
                    self.assertEqual(parse(report),report)
                    if verdict!=normal:
                        self.assertRaises(workflow.Stop,parse,{**report,'findings':[]})
                    if verdict in workflow.HUMAN_VERDICTS:
                        self.assertRaises(workflow.Stop,parse,{k:v for k,v in report.items() if k!='question'})
                    if verdict=='NEEDS_APPROVAL':
                        for question in ({'text':'Approve?','options':[],'action':''},
                                         {'text':'Approve?','options':['yes'],'action':'Use test environment'}):
                            self.assertRaises(workflow.Stop,parse,{**report,'question':question})
            other='APPROVED' if dev else 'IMPLEMENTED'
            self.assertRaises(workflow.Stop,parse,{'verdict':other,'summary':'Wrong role','findings':[]})

class InstallerTest(unittest.TestCase):
    def test_upgrade_migrates_only_known_reviewer_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'project'; root.mkdir(); (root/'.specify').mkdir()
            subprocess.run(['git','init','-q',str(root)],check=True)
            binary=Path(tmp)/'fake-opencode'; binary.write_text('#!/bin/sh\necho 1.2.3\n'); binary.chmod(0o700)
            command=[sys.executable,str(SETUP),'--project',str(root),'--opencode',str(binary)]
            def run(*args): return subprocess.run(command+list(args),capture_output=True,text=True,timeout=15)
            result=run(); self.assertEqual(result.returncode,0,result.stderr)
            agent=root/'.opencode/agents/sdd-spec-reviewer.md'
            legacy=('Последняя строка — один однострочный JSON без Markdown; поля только verdict, summary, findings, кроме question для HITL:\n'
                    '{"verdict":"APPROVED","summary":"Проверенные требования и ограничения проверки","findings":[]}\n')
            start='---\npermission:\n  edit: deny\n---\nМои инструкции.\n'
            end='\n<!-- sdd-hitl-v3 -->\nМои правила HITL.\n'
            script=root/'automation/speckit/implement.py'; script.write_text('old code')
            args=('--upgrade','--migrate-reviewer-prompts')
            uncertain=start+legacy.replace('Проверенные требования','Пользовательский пример')+end
            agent.write_text(uncertain)
            refused=run(*args);self.assertEqual(refused.returncode,2,refused.stdout+refused.stderr)
            self.assertIn('sdd-spec-reviewer.md',refused.stderr)
            self.assertEqual(agent.read_text(),uncertain)
            self.assertEqual(script.read_text(),'old code')
            original=(start+legacy+end).replace('\n','\r\n').encode();agent.write_bytes(original);agent.chmod(0o640)
            result=run(*args);self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertEqual(agent.read_bytes(),(start+end).replace('\n','\r\n').encode())
            self.assertEqual(agent.stat().st_mode & 0o777,0o640)
            backup=Path(next(line.removeprefix('Backups: ') for line in result.stdout.splitlines() if line.startswith('Backups: ')))
            import shutil
            self.addCleanup(shutil.rmtree,backup)
            self.assertEqual((backup/agent.relative_to(root)).read_bytes(),original)
            again=run(*args);self.assertEqual(again.returncode,0,again.stdout+again.stderr)
            self.assertNotIn('Backups:',again.stdout)

    def test_install_upgrade(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'project'; root.mkdir(); (root/'.specify').mkdir()
            subprocess.run(['git','init','-q',str(root)],check=True)
            binary=Path(tmp)/'fake-opencode'; binary.write_text('#!/bin/sh\necho opencode v2.5.1\n'); binary.chmod(0o700)
            command=[sys.executable,str(SETUP),'--project',str(root),'--opencode',str(binary)]
            def run(*args): return subprocess.run(command+list(args),capture_output=True,text=True,timeout=15)
            result=run(); self.assertEqual(result.returncode,0,result.stderr)
            config=root/'automation/speckit/config.json'; original=json.loads(config.read_text()); original['max_iterations']=99
            self.assertIsNone(original['feature_review_base'])
            self.assertIsNone(original['implementer_timeout_seconds'])
            self.assertEqual(set(original['models']),{'implementer','code-reviewer','security-reviewer','spec-reviewer'})
            spec=root/'.opencode/agents/sdd-spec-reviewer.md'
            qa=root/'.opencode/agents/sdd-qa-reviewer.md'
            self.assertFalse(qa.exists())
            spec.rename(qa);qa.write_text('Custom QA instructions')
            original['models'].pop('spec-reviewer')
            original['models']['qa-reviewer']='fixture/old-model'
            config.write_text(json.dumps(original))
            self.assertEqual(subprocess.run(['git','check-ignore','-q','automation/speckit/handoff.json'],cwd=root).returncode,0)
            agent=root/'.opencode/agents/sdd-implementer.md'; agent.write_text(agent.read_text()+'\nMy custom instructions\n'); exact=agent.read_bytes()
            self.assertIn(b'\npermissions:\n',exact)
            script=root/'automation/speckit/implement.py'; script.write_text('old code')
            self.assertNotEqual(run().returncode,0)
            result=run('--upgrade'); self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertEqual(qa.read_text(),'Custom QA instructions')
            self.assertEqual(spec.read_text(),installer.agent_text('spec-reviewer',2))
            self.assertEqual(json.loads(config.read_text()),original)
            self.assertEqual(agent.read_bytes(),exact)
            self.assertNotEqual(script.read_text(),'old code'); self.assertIn('Backups:',result.stdout)
            backup=Path(next(line.split('Backups: ',1)[1] for line in result.stdout.splitlines() if line.startswith('Backups: ')))
            self.assertEqual((backup/'automation/speckit/implement.py').read_text(),'old code')
            import shutil; shutil.rmtree(backup)
            # Opt-in migration appends managed text once without changing existing content.
            result=run('--upgrade','--enable-hitl-prompts');self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertEqual(agent.read_bytes(),exact) # newly installed agents already have marker
            original_without=exact.split(b'<!-- sdd-hitl-v3 -->')[0]+b'\nCustom legacy instructions\n'
            agent.write_bytes(original_without)
            result=run('--upgrade','--enable-hitl-prompts');self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            migrated=agent.read_bytes();self.assertTrue(migrated.startswith(original_without));self.assertEqual(migrated.count(b'<!-- sdd-hitl-v3 -->'),1)
            result=run('--upgrade','--enable-hitl-prompts');self.assertEqual(result.returncode,0,result.stdout+result.stderr);self.assertEqual(agent.read_bytes(),migrated)

if __name__=='__main__': unittest.main(verbosity=2)
