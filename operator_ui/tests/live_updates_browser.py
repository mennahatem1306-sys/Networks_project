"""Isolated frontend fixtures. No Gateway, broker, hardware or command requests.
Run: python operator_ui/tests/live_updates_browser.py [--baseline PATH]
Requires Python playwright and installed Microsoft Edge (or PLAYWRIGHT_CHROMIUM_EXECUTABLE).
"""
import argparse, hashlib, json, os, re, unittest
from pathlib import Path
from playwright.sync_api import sync_playwright
ROOT = Path(__file__).resolve().parents[1]
parser = argparse.ArgumentParser(); parser.add_argument('--baseline', type=Path)
args, _ = parser.parse_known_args()
HTML = (args.baseline or ROOT / 'index.html').read_text(encoding='utf-8-sig')
SNAPSHOT = dict(msg_type='STATUS_UPDATE', schema_version=1, mock=False, state='IDLE',
    operating_mode='PRODUCTION', batch_id=1, config_version=1, target_parts=100,
    produced_total=0, inspected_total=0, accepted_total=0, rejected_total=0,
    queue_waiting=0, active_job_id=None, outstanding_permit_part_id=None,
    esp32_a_online=True, esp32_b_online=False, benchmark_api_version=1, benchmark_ready=False)
RUN = dict(run_id=1, run_number=1, total_runs=1, status='RUNNING', evidence_kind='HARDWARE',
    expected_count=500, dispatched=20, protocol='tcp', statistics=dict(valid_count=15, failed_count=2, mean_rtt_ms=4.25))
STUB = """
class FixtureSocket {
 static OPEN=1; static CONNECTING=0;
 constructor(){this.readyState=0;window.sockets.push(this);setTimeout(()=>{this.readyState=1;this.onopen?.()},0)}
 close(){if(this.readyState===3)return;this.readyState=3;this.onclose?.()}
 push(message){this.onmessage?.({data:JSON.stringify(message)})}
}
window.sockets=[];window.WebSocket=FixtureSocket;
"""
HOOK = """
window.fixture={pollCommands,syncGatewayRun,refreshSnapshot,loadFinalReport,
 seedHttp(record){app.records.set(record.id,record);app.latestId=record.id;renderCommand()},
 seedMqtt(){if(typeof mqttDisplayRecord!=='undefined')mqttDisplayRecord={id:'Pending Gateway ID',type:'START_BATCH',submittedAt:new Date().toISOString(),stage:'SUBMITTED',events:[],uncertain:false}},
 age(){app.receivedAt=new Date(Date.now()-20000).toISOString()},
 connected(){return connectionReady()}};
"""
class LiveUpdates(unittest.TestCase):
 @classmethod
 def setUpClass(cls):
  cls.p = sync_playwright().start()
  cls.browser = cls.p.chromium.launch(headless=True, executable_path=os.environ.get('PLAYWRIGHT_CHROMIUM_EXECUTABLE',r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'))
 @classmethod
 def tearDownClass(cls):cls.browser.close();cls.p.stop()
 def setUp(self):
  self.status=dict(SNAPSHOT);self.run=dict(RUN);self.reads=[];self.writes=[];self.errors=[];self.status_fails=False;self.report_fails=False;self.disconnect_run=False;self.runs={}
  self.context=self.browser.new_context();self.context.add_init_script(STUB)
  self.page=self.context.new_page();self.page.on('pageerror',lambda e:self.errors.append(str(e)))
  self.page.route('**/*',self.route)
  self.page.goto('http://mct431-fixture.invalid/');self.page.wait_for_function('window.fixture && window.sockets[0]?.readyState===1')
  self.page.wait_for_function("document.getElementById('connection').textContent==='Connected'")
 def tearDown(self):
  self.assertEqual(self.writes,[], 'No non-GET requests permitted')
  self.assertEqual(self.errors,[])
  self.context.close()
 def route(self,r):
  from urllib.parse import urlparse
  path=urlparse(r.request.url).path
  if r.request.method!='GET':self.writes.append(path);return r.abort()
  if path=='/':return r.fulfill(body=HTML.replace('      restoreSession();',HOOK+'\n      restoreSession();'),content_type='text/html')
  if path=='/operator-assets/operator-mqtt.js':return r.fulfill(body="window.OperatorMqtt={create(cb){window.mqttNotify=cb;return {fresh:()=>false,pending:()=>false,disconnect(){}}}}",content_type='text/javascript')
  if path.startswith('/operator-assets/'):
   return r.fulfill(path=str(ROOT/'assets'/path.split('/operator-assets/')[1]))
  self.reads.append(path)
  if path=='/api/status':return r.fulfill(json={'error':'fixture unavailable'} if self.status_fails else self.status,status=503 if self.status_fails else 200)
  if path.startswith('/api/benchmark/runs'):
   if self.disconnect_run:self.page.evaluate('sockets.at(-1).close()')
   self.runs[self.run['run_id']]=dict(self.run)
   run=self.runs.get(int(path.rsplit('/',1)[1])) if path.rsplit('/',1)[1].isdigit() else self.run
   return r.fulfill(json={'run':run})
  if path.startswith('/api/batches/'):
   return r.fulfill(status=503 if self.report_fails else 200,json={'error':'fixture failure'} if self.report_fails else dict(self.status,batch_status='COMPLETED'))
  return r.fulfill(status=404,json={})
 def push(self,data):self.page.evaluate('(m)=>sockets.at(-1).push(m)',data)
 def text(self,id):return self.page.locator('#'+id).inner_text()
 def test_production_states_counts_queue_results_and_logs(self):
  for state in ['RUNNING','PAUSED','FAULT','IDLE']:
   self.status.update(state=state,produced_total=12,inspected_total=9,accepted_total=7,rejected_total=2,
    queue_waiting=3,active_job_id=44,outstanding_permit_part_id=13,esp32_b_online=True)
   self.push(self.status);self.assertEqual(self.text('state-badge'),state)
  for id,value in [('produced-total','12'),('inspected-total','9'),('accepted-total','7'),('rejected-total','2'),('station-b-online','Online')]:self.assertEqual(self.text(id),value)
  self.assertEqual(self.page.locator('.queue-slot.occupied').count(),3)
  self.assertIn('13',self.text('production-operation'));self.assertIn('44',self.text('inspection-operation'))
  result=dict(msg_type='INSPECTION_RESULT',event_id=123,batch_id=1,part_id=7,job_id=44,config_version=1,result='PASS')
  self.push(result);self.push(result);self.assertEqual(self.text('results-count'),'1 results')
  self.assertEqual(self.page.locator('#events li[data-kind="Inspection"]').count(),1)
 def test_http_command_stages(self):
  record=dict(id=17,type='PAUSE_BATCH',payload={},submittedAt='2026-12-01T00:00:00Z',stage='SUBMITTED',events=[],wsCounts={},visibleCounts={},uncertain=False,lastChecked=0)
  self.page.evaluate('(r)=>fixture.seedHttp(r)',record)
  for i,stage in enumerate(['DELIVERED','ACCEPTED','COMPLETED']):
   self.push(dict(msg_type='COMMAND_EVENT',cmd_id=17,event=stage,event_id=200+i));self.assertEqual(self.text('command-stage'),stage)
  self.assertEqual(self.page.locator('#command-stages li').count(),4)
 def test_silent_stream_checks_http_and_marks_failure_stale(self):
  self.status.update(produced_total=23);self.page.evaluate('fixture.age()');self.page.evaluate('fixture.pollCommands()')
  self.assertEqual(self.text('produced-total'),'23')
  self.status_fails=True;self.page.evaluate('fixture.age()');self.page.evaluate('fixture.pollCommands()')
  self.assertFalse(self.page.evaluate('fixture.connected()'));self.assertIn('Last known',self.text('state-badge'))
 def test_close_and_reconnect_without_refresh(self):
  self.page.evaluate('sockets.at(-1).close()');self.assertIn('Disconnected',self.text('connection'))
  self.page.wait_for_function('window.sockets.length===2');self.page.wait_for_function('fixture.connected()')
  self.status.update(produced_total=32);self.push(self.status);self.assertEqual(self.text('produced-total'),'32')
 def select_gateway(self):
  self.status.update(operating_mode='BENCHMARKING');self.push(self.status)
  self.page.locator('#benchmark-source').select_option('gateway')
  self.page.wait_for_function("document.getElementById('benchmark-status').textContent.includes('Hardware')")
 def test_benchmark_progress_statistics_and_next_run(self):
  self.select_gateway();self.assertIn('20 / 500',self.text('benchmark-count'));self.assertIn('4.25',self.text('benchmark-statistics'))
  self.run=dict(self.run,status='COMPLETED',dispatched=500);self.page.evaluate('fixture.syncGatewayRun()')
  self.run=dict(self.run,run_id=2,status='RUNNING',protocol='udp',dispatched=10)
  self.page.evaluate('fixture.syncGatewayRun()');self.assertIn('UDP',self.text('benchmark-status'));self.assertEqual(self.text('benchmark-count'),'10 / 500')
 def test_benchmark_backend_failure_count(self):
  self.select_gateway();self.assertIn('Failed',self.text('benchmark-statistics'))
 def test_inflight_benchmark_does_not_clear_disconnect_staleness(self):
  self.select_gateway();self.disconnect_run=True;self.run=dict(self.run,dispatched=400)
  self.page.evaluate('fixture.syncGatewayRun()')
  self.assertIn('STALE',self.text('benchmark-status'));self.assertEqual(self.text('benchmark-count'),'20 / 500')
 def test_mqtt_stages_render_latest_panel(self):
  self.page.evaluate('fixture.seedMqtt()')
  for index,stage in enumerate(['SUBMITTED','DELIVERED','ACCEPTED','COMPLETED']):
   command=dict(cmdId=99,stage=stage,stages=['DELIVERED','ACCEPTED','COMPLETED'][:index],requestId='saved-fixture',brokerAcknowledged=True)
   self.page.evaluate('(command)=>mqttNotify({connection:"CONNECTED",fresh:true,snapshot:{state:"RUNNING",mode:"PRODUCTION"},command})',command)
   self.assertEqual(self.text('command-stage'),stage)
  self.assertEqual(self.page.locator('#command-stages li').count(),4)
 def test_final_report_retry_and_status(self):
  self.status.update(batch_status='COMPLETED',state='IDLE',produced_total=100)
  self.report_fails=True;self.push(self.status)
  self.page.wait_for_function("document.getElementById('report-note').textContent.includes('failed')")
  self.report_fails=False;self.push(self.status)
  self.page.wait_for_function("document.getElementById('report-note').textContent.includes('confirmed')",timeout=1500)
  self.assertEqual(self.text('report-status'),'Batch Completed')
 def test_high_rate_fixture_bounded_ui(self):
  self.page.evaluate('''(base)=>{for(let i=1;i<=400;i++){
    sockets.at(-1).push({...base,state:'RUNNING',produced_total:i});
    sockets.at(-1).push({msg_type:'INSPECTION_RESULT',event_id:i,batch_id:1,part_id:i,job_id:i,result:i%2?'PASS':'FAIL'});
  }}''',self.status)
  self.assertEqual(self.text('produced-total'),'400');self.assertLessEqual(self.page.locator('#events li').count(),100)
  self.assertEqual(self.page.locator('#inspection-results tr').count(),30);self.assertLessEqual(self.page.locator('.conveyor-sweet').count(),2)
if __name__=='__main__':unittest.main(argv=['live_updates_browser.py'],verbosity=2)
