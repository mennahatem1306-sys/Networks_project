"""Selected TCP production integration, using actual portable C++ loops on localhost.

No ESP, Wi-Fi, live Gateway, benchmark dataset or production database is used.
All ports are allocated dynamically on 127.0.0.1. The proxy is test-only.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
from pathlib import Path
import queue
import select
import shutil
import socket
import sqlite3
import subprocess
import sys
from threading import Event, Lock, Thread
from time import monotonic, sleep

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from gateway.bridge import TeamGateway
from gateway.transports.gateway_tcp import encode_message
from gateway_loopback import NativeSerial


def utc():
    return datetime.now(timezone.utc).isoformat()


class Proxy:
    """Original localhost frame bytes, plus explicit controlled drop/replay actions."""
    def __init__(self, destination, file, policy=None):
        self.destination, self.file, self.policy = destination, file, policy
        self.listener = socket.create_server(("127.0.0.1", 0))
        self.listener.settimeout(.1)
        self.port = self.listener.getsockname()[1]
        self.stop = Event()
        self.actions = queue.Queue()
        self.frames, self.errors = [], []
        self.lock = Lock()
        self.thread = Thread(target=self.run, daemon=True)
        self.thread.start()

    def record(self, direction, wire, action="forward"):
        message = json.loads(wire[4:])
        record = dict(utc=utc(), monotonic_s=monotonic(), evidence_kind="NATIVE_SOFTWARE",
                      hardware_test=False, direction=direction, action=action,
                      raw_frame_hex=wire.hex(), payload_length=len(wire)-4, message=message)
        with self.lock:
            self.frames.append(record)
            self.file.write(json.dumps(record)+"\n")
            self.file.flush()

    def matching(self, direction=None, kind=None, job=None):
        with self.lock:
            return [r for r in self.frames if (not direction or r['direction']==direction)
                    and (not kind or r['message']['msg_type']==kind)
                    and (job is None or r['message'].get('job_id')==job)]

    def run(self):
        while not self.stop.is_set():
            try:
                station, _ = self.listener.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            gateway = None
            try:
                gateway = socket.create_connection(self.destination, timeout=2)
                station.settimeout(2)
                buffers = {station:bytearray(), gateway:bytearray()}
                connected = True
                while connected and not self.stop.is_set():
                    try:
                        action, wire = self.actions.get_nowait()
                        if action == 'disconnect':
                            break
                        self.record('B_TO_GATEWAY', wire, 'controlled_exact_replay')
                        gateway.sendall(wire)
                    except queue.Empty:
                        pass
                    readable, _, _ = select.select([station,gateway],[],[],.01)
                    for source in readable:
                        data = source.recv(8192)
                        if not data:
                            connected = False
                            break
                        buffer = buffers[source]
                        buffer.extend(data)
                        while len(buffer)>=4:
                            n=int.from_bytes(buffer[:4],'big')
                            if not 1<=n<=1024:
                                raise ValueError('Invalid localhost test frame length')
                            if len(buffer)<n+4:
                                break
                            wire=bytes(buffer[:n+4]);del buffer[:n+4]
                            direction='B_TO_GATEWAY' if source is station else 'GATEWAY_TO_B'
                            message=json.loads(wire[4:])
                            drop=bool(self.policy and self.policy(direction,message))
                            self.record(direction,wire,'controlled_drop' if drop else 'forward')
                            if not drop:
                                (gateway if source is station else station).sendall(wire)
            except (ConnectionError,OSError) as error:
                # Deliberate connection closure is an observed event, not a test failure.
                logging.info('Localhost proxy connection ended: %s',error)
            except Exception as error:
                self.errors.append(repr(error))
            finally:
                station.close()
                if gateway is not None:
                    gateway.close()

    def close(self):
        self.stop.set();self.listener.close();self.thread.join(4)
        if self.thread.is_alive():
            raise RuntimeError('Localhost proxy did not stop')


class Session:
    def __init__(self, folder, board_a, board_b, policy=None, capture_interface=None,
                 dumpcap=None, capture_duration=12):
        self.folder=folder;folder.mkdir(parents=True,exist_ok=False)
        self.serial_trace=(folder/'native-serial-slip.jsonl').open('w',encoding='utf-8')
        sink=self.serial_trace
        class RecordedSerial(NativeSerial):
            def record(self,direction,**fields):
                sink.write(json.dumps(dict(utc=utc(),monotonic_s=monotonic(),
                    evidence_kind='NATIVE_SOFTWARE',hardware_test=False,direction=direction,**fields))+'\n');sink.flush()
        self.log=logging.FileHandler(folder/'gateway.log',encoding='utf-8')
        self.log.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(message)s'))
        logging.getLogger('uvicorn.error').addHandler(self.log)
        logging.getLogger('uvicorn.error').setLevel(logging.INFO)
        self.gateway=TeamGateway('native-test',('127.0.0.1',0),folder/'production-software.sqlite3',
                                 open_port=lambda *a,**kw:RecordedSerial(str(board_a)))
        self.frames=(folder/'tcp-localhost-original-frames.jsonl').open('w',encoding='utf-8')
        self.proxy=Proxy(self.gateway.tcp.listener.getsockname(),self.frames,policy)
        self.capture=None;self.capture_log=None
        gateway_port=self.gateway.tcp.listener.getsockname()[1]
        if capture_interface:
            capture_filter=f'tcp port {gateway_port} or tcp port {self.proxy.port}'
            self.capture_log=(folder/'dumpcap.log').open('w',encoding='utf-8')
            capture_file=folder/'native-localhost-original.pcapng'
            self.capture=subprocess.Popen([str(dumpcap),'-i',capture_interface,'-f',capture_filter,
                '-a',f'duration:{capture_duration}','-w',str(capture_file)],
                stdout=self.capture_log,stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            until=monotonic()+5
            while not capture_file.exists() and monotonic()<until and self.capture.poll() is None:
                sleep(.02)
            if not capture_file.exists() or self.capture.poll() is not None:
                raise RuntimeError('Optional localhost capture did not start; inspect dumpcap.log')
            sleep(.15)
            self.save('capture-metadata.json',dict(interface=capture_interface,filter=capture_filter,
                gateway_listener_port=gateway_port,proxy_listener_port=self.proxy.port,
                file=str(capture_file),scope='Only these native localhost test ports; no physical ESP/Wi-Fi'))
        self.board_log=(folder/'esp32b-native.log').open('w',encoding='utf-8')
        env=dict(os.environ,MCT431_HOST_CONTROL_PORT=str(self.proxy.port))
        self.board=subprocess.Popen([str(board_b)],env=env,stdout=self.board_log,stderr=subprocess.STDOUT)
        self.wait(lambda:self.status()['esp32_a_online'] and self.status()['esp32_b_online'])

    def status(self):
        return self.gateway.snapshot()

    def wait(self, predicate, seconds=15):
        end=monotonic()+seconds
        while monotonic()<end:
            if self.proxy.errors:
                raise AssertionError(self.proxy.errors)
            self.gateway.tick()
            value=predicate()
            if value:
                return value
            sleep(.004)
        raise TimeoutError(json.dumps(self.status(),default=str))

    def dwell(self,seconds):
        end=monotonic()+seconds
        self.wait(lambda:monotonic()>=end,seconds+2)

    def command(self,kind,**fields):
        cmd=self.gateway.reserve_id()
        initial=self.gateway.submit(dict(schema_version=1,cmd_id=cmd,msg_type=kind,**fields))
        assert not initial.get('error'),initial
        final=self.wait(lambda:(r if r['events'] and r['events'][-1]['event'] in ['COMPLETED','FAILED','REJECTED'] else None)
                        if (r:=self.gateway.command_status(cmd)) else None)
        assert final['events'][-1]['event']=='COMPLETED',final
        assert [e['event'] for e in final['events']]==['DELIVERED','ACCEPTED','COMPLETED'],final
        return final

    def config(self,target=10,cycle=30,inspection=70,n=3,k=0):
        return self.command('SET_BATCH_CONFIG',target_parts=target,cycle_time_ms=cycle,
                            inspection_time_ms=inspection,rule_n=n,rule_k=k)

    def start(self,target):
        self.command('START_BATCH',target_parts=target)
        return self.status()['batch_id']

    def rows(self,sql,args=()):
        with sqlite3.connect(self.folder/'production-software.sqlite3') as c:
            c.row_factory=sqlite3.Row
            return [dict(r) for r in c.execute(sql,args)]

    def completed(self):
        self.wait(lambda:self.status()['batch_status']=='COMPLETED')
        status=self.status()
        assert status['accepted_total']+status['rejected_total']==status['inspected_total']==status['produced_total']==status['target_parts'],status
        for job in self.rows('select j.*,c.rule_n,c.rule_k,c.inspection_time_ms from inspection_jobs j join configurations c using(config_version) where j.batch_id=?',(status['batch_id'],)):
            assert job['result']==('FAIL' if (job['part_id']+job['rule_k'])%job['rule_n']==0 else 'PASS'),job
            report=json.loads(job['report'])
            assert report['inspection_elapsed_ms']>=job['inspection_time_ms'],job
        return status

    def counts(self):
        return tuple(self.status()[key+'_total'] for key in ['produced','inspected','accepted','rejected'])

    def save(self,name,body):
        (self.folder/name).write_text(json.dumps(dict(hardware_test=False,evidence_kind='NATIVE_SOFTWARE',**body),indent=2),encoding='utf-8')

    def close(self):
        try:
            self.save('final-status.json',dict(snapshot=self.status()))
            for table in ['batches','parts','inspection_jobs','commands','configurations','message_events']:
                (self.folder/(table+'.json')).write_text(json.dumps(self.rows('select * from '+table),indent=2),encoding='utf-8')
        finally:
            self.gateway.close();self.proxy.close()
            self.board.terminate();self.board.wait(5);self.board_log.close()
            self.frames.close();self.serial_trace.close()
            logging.getLogger('uvicorn.error').removeHandler(self.log);self.log.close()
            if self.capture is not None:
                if self.capture.wait(timeout=20)!=0:
                    raise RuntimeError('Localhost capture failed; inspect dumpcap.log')
                self.capture_log.close()


def normal(s):
    s.config();s.start(10);status=s.completed()
    assert s.counts()==(10,10,7,3),status
    requests=s.proxy.matching('GATEWAY_TO_B','INSPECT_PART')
    for req in requests:
        job=req['message']['job_id']
        stages=[r['message']['msg_type'] for r in s.proxy.matching('B_TO_GATEWAY',job=job)]
        assert stages[:3]==['DELIVERY_ACK','ACCEPTED','INSPECTION_RESULT'],stages
    s.save('assertions.json',dict(verified=['Real portable C++ PASS/FAIL','10/10/7/3','Distinct ACK stages','TCP prefix and job IDs'],snapshot=status))


def runtime(s):
    s.config(target=8,cycle=30,inspection=400);s.start(8)
    s.wait(lambda:s.status()['queue_waiting']==5 and s.status()['active_job_id'])
    first=s.status()['active_job_id'];old=s.rows('select * from inspection_jobs where job_id=?',(first,))[0]
    already_dispatched={j['job_id'] for j in s.rows('select * from inspection_jobs') if j['status']!='QUEUED'}
    before=len(s.rows('select * from parts'))
    assert s.gateway.core.request_production_permit().error_code=='QUEUE_FULL'
    assert len(s.rows('select * from parts'))==before
    s.config(target=8,cycle=20,inspection=80,n=2,k=1)
    result=s.completed()
    original=s.rows('select * from inspection_jobs where job_id=?',(first,))[0]
    assert original['config_version']==old['config_version']
    assert json.loads(original['report'])['inspection_elapsed_ms']>=400
    newer=[j for j in s.rows('select * from inspection_jobs where batch_id=?',(result['batch_id'],))
           if j['job_id'] not in already_dispatched]
    assert newer
    assert all(j['config_version']!=old['config_version'] for j in newer),newer
    assert len(s.rows('select distinct config_version from parts'))==2
    s.save('assertions.json',dict(verified=['Queue-full denies another permit','Runtime N3/K0 to N2/K1','Runtime production30ms to20ms','Inspection400ms to80ms','Active job retains configuration snapshot'],first_job=original,final=result))


def controls(s):
    s.config(target=20,cycle=40,inspection=120);s.start(20)
    s.wait(lambda:s.status()['produced_total']>=3)
    batch=s.status()['batch_id'];s.command('PAUSE_BATCH',batch_id=batch)
    assert s.status()['state']=='PAUSED'
    counts=s.counts();s.dwell(.25);assert s.counts()==counts
    s.command('RESUME_BATCH',batch_id=batch)
    s.wait(lambda:s.status()['inspected_total']>counts[1])
    s.command('STOP_BATCH',batch_id=batch)
    assert s.status()['state']=='IDLE' and s.status()['batch_status']=='ABORTED'
    assert s.status()['produced_total']<20
    partial=s.counts();assert partial[2]+partial[3]==partial[1]<=partial[0]
    s.config(target=2);s.start(2);s.completed()
    assert s.rows('select batch_status from batches where batch_id=?',(batch,))[0]['batch_status']=='ABORTED'
    s.save('assertions.json',dict(verified=['Start/Pause/Resume/Stop','Paused counts settle','Stop aborts partial batch','Next batch can complete'],stopped_batch=batch,partial_counts=partial))


def duplicates(s):
    s.config(target=3,inspection=350);s.start(3)
    s.wait(lambda:s.rows("select * from inspection_jobs where status='IN_PROGRESS'"))
    original=s.proxy.matching('GATEWAY_TO_B','INSPECT_PART')[0]['message'];job=original['job_id']
    s.gateway.tcp.send(original)
    s.completed();counts=s.counts()
    first=s.proxy.matching('B_TO_GATEWAY','INSPECTION_RESULT',job)[0]['message']
    s.gateway.tcp.send(original)
    s.wait(lambda:s.rows("select * from message_events where job_id=? and stage='DUPLICATE'",(job,)))
    assert s.counts()==counts
    replay=s.proxy.matching('B_TO_GATEWAY','INSPECTION_RESULT',job)[-1]['message']
    assert {k:v for k,v in first.items() if k!='seq'}=={k:v for k,v in replay.items() if k!='seq'}
    assert len(s.rows("select * from message_events where msg_type='INSPECTION_RESULT' and stage='COMPLETED' and job_id=?",(job,)))==1
    s.save('assertions.json',dict(verified=['Duplicate active request uses new transmission seq','Known completed request returns cached result','Duplicate result committed once'],job_id=job,before=counts,after=s.counts(),original_result=first,replayed_result=replay))


def ack_policy(exhaust=False):
    selected={'job':None,'dropped':set()}
    def policy(direction,m):
        if direction=='GATEWAY_TO_B' and m['msg_type']=='INSPECT_PART' and selected['job'] is None:
            selected['job']=m['job_id']
        if selected['job'] is None or direction!='B_TO_GATEWAY' or m.get('job_id')!=selected['job']:
            return False
        kind=m['msg_type']
        if kind not in ['DELIVERY_ACK','ACCEPTED','INSPECTION_RESULT']:
            return False
        if exhaust:
            return True
        if kind in ['DELIVERY_ACK','ACCEPTED'] and kind not in selected['dropped']:
            selected['dropped'].add(kind);return True
        return False
    return selected,policy


def lost_ack(s):
    s.config(target=1,inspection=1300);s.start(1);s.completed()
    attempts=s.proxy.matching('GATEWAY_TO_B','INSPECT_PART')
    assert len(attempts)==2,attempts
    assert len({a['message']['job_id'] for a in attempts})==1
    assert len({a['message']['seq'] for a in attempts})==2
    drops=[r for r in s.proxy.matching('B_TO_GATEWAY') if r['action']=='controlled_drop']
    assert [r['message']['msg_type'] for r in drops]==['DELIVERY_ACK','ACCEPTED']
    s.save('assertions.json',dict(verified=['First application ACK pair lost','1s delivery retry','Same logical job/new sequence','One committed result'],attempts=attempts))


def exhaustion(s):
    s.config(target=3,inspection=5000);batch=s.start(3)
    s.wait(lambda:s.status()['state']=='FAULT',8)
    s.wait(lambda:s.status()['esp32_a_online'] and s.status()['esp32_b_online'],8)
    s.dwell(.2)
    attempts=s.proxy.matching('GATEWAY_TO_B','INSPECT_PART')
    assert len(attempts)==4,attempts
    assert len({a['message']['job_id'] for a in attempts})==1
    assert len({a['message']['seq'] for a in attempts})==4
    row=s.rows('select * from batches where batch_id=?',(batch,))[0]
    assert row['batch_status']=='ABORTED' and 'RETRY_EXHAUSTED' in row['abortion_reason'],row
    assert row['inspected_total']==0
    assert s.status()['state']=='FAULT'
    s.save('assertions.json',dict(verified=['Four total attempts/no fifth','Heartbeats continue through retry window','Retry exhaustion faults/aborts','Reconnect alone does not reset Fault'],attempts=attempts,batch=row))


def stale_recovery(s):
    s.config(target=6,cycle=20,inspection=50);s.start(6);s.completed()
    old=s.proxy.matching('B_TO_GATEWAY','INSPECTION_RESULT')[-1]
    s.config(target=10,cycle=40,inspection=300);interrupted=s.start(10)
    s.wait(lambda:s.status()['active_job_id'])
    s.proxy.actions.put(('disconnect',None))
    s.wait(lambda:s.status()['state']=='FAULT')
    s.wait(lambda:s.status()['esp32_a_online'] and s.status()['esp32_b_online'])
    assert s.rows('select batch_status from batches where batch_id=?',(interrupted,))[0]['batch_status']=='ABORTED'
    s.command('RESET_FAULT');assert s.status()['state']=='IDLE'
    s.config(target=2,inspection=100)
    before=s.counts();session=s.gateway.tcp.session
    assert old['message']['session_id']!=session
    assert old['message']['seq']>s.gateway.tcp.last_seq
    wire=bytes.fromhex(old['raw_frame_hex']);s.proxy.actions.put(('replay',wire))
    s.wait(lambda:any(r['action']=='controlled_exact_replay' for r in s.proxy.matching('B_TO_GATEWAY')))
    s.dwell(.1);assert s.counts()==before
    assert not s.rows("select * from message_events where stage='DUPLICATE' and job_id=?",(old['message']['job_id'],))
    s.start(2);s.completed()
    assert s.rows('select batch_status from batches where batch_id=?',(interrupted,))[0]['batch_status']=='ABORTED'
    s.save('assertions.json',dict(verified=['Disconnect aborts active batch','Fresh sessions plus explicit Fault reset','Exact old-session frame rejected before duplicate commit','Aborted batch never auto-resumes','Fresh batch completes'],old_result=old,current_session=session,interrupted_batch=interrupted,before_replay_counts=before,exact_replay_sha256=hashlib.sha256(wire).hexdigest()))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--board-a',type=Path,required=True);parser.add_argument('--board-b',type=Path,required=True)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--capture-interface',help='Optional localhost interface, never the physical Wi-Fi interface')
    parser.add_argument('--dumpcap',type=Path,default=Path('C:/Program Files/Wireshark/dumpcap.exe'))
    parser.add_argument('--capture-duration',type=int,default=12)
    args=parser.parse_args();out=args.output.resolve();out.mkdir(parents=True,exist_ok=False)
    results=[]
    try:
        for name,test,mode in [('normal',normal,None),('runtime-config-backpressure',runtime,None),
            ('controls',controls,None),('duplicates',duplicates,None),('lost-ack',lost_ack,False),
            ('retry-exhaustion',exhaustion,True),('stale-recovery',stale_recovery,None)]:
            session=None;started=monotonic()
            try:
                policy=ack_policy(mode)[1] if mode is not None else None
                session=Session(out/name,args.board_a.resolve(strict=True),args.board_b.resolve(strict=True),policy,
                                args.capture_interface,args.dumpcap,args.capture_duration)
                test(session);results.append(dict(case=name,status='PASS',elapsed_s=monotonic()-started));print('PASS',name,flush=True)
            except Exception as error:
                results.append(dict(case=name,status='FAIL',error=repr(error),elapsed_s=monotonic()-started));raise
            finally:
                if session is not None:session.close()
    finally:
        (out/'software-test-results.json').write_text(json.dumps(dict(recorded_utc=utc(),hardware_test=False,
            selected_protocol='TCP',network='127.0.0.1 ephemeral ports only',source_root=str(ROOT),
            board_a_sha256=hashlib.sha256(args.board_a.read_bytes()).hexdigest(),
            board_b_sha256=hashlib.sha256(args.board_b.read_bytes()).hexdigest(),cases=results),indent=2),encoding='utf-8')


if __name__=='__main__':
    main()
