import logging
import socket
import threading
from flask import Flask, request
from pynput.keyboard import Controller

logging.getLogger('werkzeug').setLevel(logging.ERROR)

app = Flask(__name__)
kb = Controller()
kb_lock = threading.Lock()
VALID_KEYS = frozenset({'W', 'w', 'S', 's', '0', 'A', 'a', 'D', 'd', 'c', ' '})
last_sid = None
last_seq = 0

HTML = """
<!DOCTYPE html>
<html lang="ko">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0, user-scalable=no">
    <title>Zero-Lag RC</title>
    <style>
        * { box-sizing: border-box; user-select: none; -webkit-user-select: none; -webkit-touch-callout: none; touch-action: none; }
        body { margin: 0; background: #111; color: white; font-family: sans-serif; display: flex; flex-direction: column; height: 100vh; height: 100dvh; overflow: hidden; }
        #top { display: flex; justify-content: space-between; align-items: center; padding: 10px 20px; background: #222; }
        #stopBtn { padding: 10px 24px; font-size: 16px; font-weight: bold; background: #ff1744; color: white; border: none; border-radius: 8px; cursor: pointer; }
        #pads { display: flex; flex: 1; justify-content: space-around; align-items: center; gap: 16px; padding: 10px; }
        .pad-wrap { display: flex; flex-direction: column; align-items: center; }
        .pad-title { margin-bottom: 10px; font-weight: bold; color: #aaa; font-size: 14px; }
        #throttlePad { width: min(120px, 28vw); height: min(250px, 55dvh); background: #2a2a2a; border: 3px solid #444; border-radius: 20px; position: relative; }
        #steerPad { width: min(250px, 56vw); height: min(120px, 28dvh); background: #2a2a2a; border: 3px solid #444; border-radius: 20px; position: relative; }
        .knob { width: 65px; height: 65px; background: #00e676; border-radius: 50%; position: absolute; transform: translate(-50%, -50%); pointer-events: none; }
    </style>
</head>
<body>
    <div id="top">
        <span id="status" style="color:#00e676; font-weight:bold;">준비 완료</span>
        <button id="stopBtn">STOP</button>
    </div>
    <div id="pads">
        <div class="pad-wrap">
            <div class="pad-title">엑셀 / 후진</div>
            <div id="throttlePad"><div id="tKnob" class="knob" style="left:50%; top:50%;"></div></div>
        </div>
        <div class="pad-wrap">
            <div class="pad-title">좌 / 우 핸들</div>
            <div id="steerPad"><div id="sKnob" class="knob" style="left:50%; top:50%; background:#29b6f6;"></div></div>
        </div>
    </div>

    <script>
        const status = document.getElementById('status');
        const tPad = document.getElementById('throttlePad'), tKnob = document.getElementById('tKnob');
        const sPad = document.getElementById('steerPad'), sKnob = document.getElementById('sKnob');

        const sid = Math.random().toString(36).slice(2, 10);
        let seq = 0;
        let curDrive = '0', curSteer = 'c';
        let tPointerId = null, sPointerId = null;

        function setStatus(text, ok = true) {
            status.style.color = ok ? '#00e676' : '#ff5252';
            status.innerText = text;
        }

        // 구동+조향 상태를 세트로 묶어서 즉시 전송 (한쪽 씹힘·순서 역전 방지)
        function syncState(forceCmd = null, urgent = false) {
            const payload = forceCmd ?? (curDrive + curSteer);
            const s = ++seq;
            setStatus(`구동: [${curDrive}] / 조향: [${curSteer}]`);
            fetch(`/cmd?k=${encodeURIComponent(payload)}&sid=${sid}&s=${s}`, {
                cache: 'no-store',
                keepalive: urgent
            }).then((res) => {
                if (!res.ok) setStatus('서버 응답 오류', false);
            }).catch(() => {
                setStatus('연결 끊김', false);
            });
        }

        function emergencyStop() {
            tPointerId = null; sPointerId = null;
            tKnob.style.top = '50%'; sKnob.style.left = '50%';
            curDrive = '0'; curSteer = 'c';
            syncState(' ', true);
        }

        // 1. 엑셀 패드 (Pointer 이벤트로 손가락 개별 락온)
        tPad.addEventListener('pointerdown', (e) => {
            if (tPointerId !== null || (e.button && e.button !== 0)) return;
            tPointerId = e.pointerId;
            tPad.setPointerCapture(e.pointerId);
            moveThrottle(e);
        });
        tPad.addEventListener('pointermove', (e) => {
            if (e.pointerId === tPointerId) moveThrottle(e);
        });
        function endThrottle(e) {
            if (e.pointerId === tPointerId) {
                tPointerId = null;
                tKnob.style.top = '50%';
                curDrive = '0';
                syncState('0' + curSteer);
            }
        }
        tPad.addEventListener('pointerup', endThrottle);
        tPad.addEventListener('pointercancel', endThrottle);
        tPad.addEventListener('lostpointercapture', endThrottle);

        function moveThrottle(e) {
            const rect = tPad.getBoundingClientRect();
            let y = Math.max(0, Math.min(rect.height, e.clientY - rect.top));
            tKnob.style.top = y + 'px';
            let val = Math.round(((rect.height / 2 - y) / (rect.height / 2)) * 100);

            let cmd = '0';
            if (val > 50) cmd = 'W';
            else if (val > 15) cmd = 'w';
            else if (val < -50) cmd = 'S';
            else if (val < -15) cmd = 's';

            if (cmd !== curDrive) {
                curDrive = cmd;
                // 엑셀 움직일 때 현재 조향값(손 뗐으면 'c')도 같이 확인사살 전송!
                syncState();
            }
        }

        // 2. 조향 패드 (손 떼는 순간 즉시 'c' 복귀)
        sPad.addEventListener('pointerdown', (e) => {
            if (sPointerId !== null || (e.button && e.button !== 0)) return;
            sPointerId = e.pointerId;
            sPad.setPointerCapture(e.pointerId);
            moveSteer(e);
        });
        sPad.addEventListener('pointermove', (e) => {
            if (e.pointerId === sPointerId) moveSteer(e);
        });
        function endSteer(e) {
            if (e.pointerId === sPointerId) {
                sPointerId = null;
                sKnob.style.left = '50%';
                curSteer = 'c';
                syncState('c' + curDrive);
            }
        }
        sPad.addEventListener('pointerup', endSteer);
        sPad.addEventListener('pointercancel', endSteer);
        sPad.addEventListener('lostpointercapture', endSteer);

        function moveSteer(e) {
            const rect = sPad.getBoundingClientRect();
            let x = Math.max(0, Math.min(rect.width, e.clientX - rect.left));
            sKnob.style.left = x + 'px';
            let val = Math.round(((x - rect.width / 2) / (rect.width / 2)) * 100);

            let cmd = 'c';
            if (val > 50) cmd = 'D';
            else if (val > 15) cmd = 'd';
            else if (val < -50) cmd = 'A';
            else if (val < -15) cmd = 'a';

            if (cmd !== curSteer) {
                curSteer = cmd;
                syncState();
            }
        }

        document.getElementById('stopBtn').addEventListener('pointerdown', emergencyStop);
        function stopIfActive() {
            if (curDrive !== '0' || curSteer !== 'c' || tPointerId !== null || sPointerId !== null) {
                emergencyStop();
            }
        }
        window.addEventListener('blur', stopIfActive);
        document.addEventListener('visibilitychange', () => {
            if (document.hidden) stopIfActive();
        });
    </script>
</body>
</html>
"""

@app.route('/')
def index():
    return HTML

@app.route('/cmd')
def cmd():
    global last_sid, last_seq
    keys = request.args.get('k', '')[:8]
    sid = request.args.get('sid')
    seq = request.args.get('s', type=int)

    with kb_lock:
        if sid is not None and seq is not None:
            if sid == last_sid and seq <= last_seq:
                return "", 204, {"Cache-Control": "no-store"}
            last_sid = sid
            last_seq = seq
        for k in keys:
            if k in VALID_KEYS:
                kb.press(k)
                kb.release(k)
    return "", 204, {"Cache-Control": "no-store"}

def get_local_ip():
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"

if __name__ == '__main__':
    ip = get_local_ip()
    print(f"Zero-Lag RC 서버 실행 중: http://{ip}:5000 (로컬: http://127.0.0.1:5000)")
    app.run(host='0.0.0.0', port=5000, threaded=True)
