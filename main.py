import sys
import json
import threading

import paho.mqtt.client as mqtt

from PyQt5.QtWidgets import QApplication, QMainWindow
from PyQt5.QtCore    import QTimer, QDateTime, pyqtSignal, QObject

from tela import Ui_MainWindow

# ─────────────────────────────────────────────────────────────
#  CONFIGURAÇÕES
# ─────────────────────────────────────────────────────────────
MQTT_BROKER      = "broker.emqx.io"
MQTT_PORT        = 1883
TOPIC_SINALEIRAS = "nickfer/sinaleiras"        # ESP32 → PC
TOPIC_AMARELO    = "nickfer/comando/amarelo"   # PC → ESP32
TOPIC_PEDESTRE   = "nickfer/comando/pedestre"  # PC → ESP32

# ─────────────────────────────────────────────────────────────
#  CORES DOS LEDS
# ─────────────────────────────────────────────────────────────
COR_VERDE_ON  = "background-color: lime;    border-radius: 15px; border: 2px solid black;"
COR_VERDE_OFF = "background-color: #1a3d1a; border-radius: 15px; border: 2px solid black;"
COR_AMAR_ON   = "background-color: yellow;  border-radius: 15px; border: 2px solid black;"
COR_AMAR_OFF  = "background-color: #3d3a00; border-radius: 15px; border: 2px solid black;"
COR_VERM_ON   = "background-color: red;     border-radius: 15px; border: 2px solid black;"
COR_VERM_OFF  = "background-color: #3d0000; border-radius: 15px; border: 2px solid black;"

# ─────────────────────────────────────────────────────────────
#  BRIDGE MQTT → Qt  (thread-safe via pyqtSignal)
# ─────────────────────────────────────────────────────────────
class MqttBridge(QObject):
    sinal_mensagem = pyqtSignal(str)
    sinal_conexao  = pyqtSignal(bool)

    def __init__(self):
        super().__init__()
        self.client    = None
        self.conectado = False

    def conectar(self, broker, porta):
        self.client = mqtt.Client(client_id="supervisorio_pc")
        self.client.on_connect    = self._on_connect
        self.client.on_disconnect = self._on_disconnect
        self.client.on_message    = self._on_message
        try:
            self.client.connect(broker, porta, keepalive=30)
            t = threading.Thread(target=self.client.loop_forever, daemon=True)
            t.start()
        except Exception as e:
            self.sinal_conexao.emit(False)
            print(f"[MQTT] Erro ao conectar: {e}")

    def desconectar(self):
        if self.client:
            self.client.disconnect()

    def publicar(self, topico, payload):
        if self.client and self.conectado:
            self.client.publish(topico, payload)
            print(f"[MQTT] → {topico}: {payload}")

    def _on_connect(self, client, userdata, flags, rc):
        self.conectado = (rc == 0)
        self.sinal_conexao.emit(self.conectado)
        if self.conectado:
            client.subscribe(TOPIC_SINALEIRAS)
            print(f"[MQTT] Conectado, inscrito em '{TOPIC_SINALEIRAS}'")

    def _on_disconnect(self, client, userdata, rc):
        self.conectado = False
        self.sinal_conexao.emit(False)
        print("[MQTT] Desconectado")

    def _on_message(self, client, userdata, msg):
        payload = msg.payload.decode("utf-8", errors="ignore")
        print(f"[MQTT] ← {msg.topic}: {payload}")
        self.sinal_mensagem.emit(payload)


# ─────────────────────────────────────────────────────────────
#  JANELA PRINCIPAL
# ─────────────────────────────────────────────────────────────
class Supervisorio(QMainWindow):
    def __init__(self):
        super().__init__()

        # Carrega o layout do Qt Designer
        self.ui = Ui_MainWindow()
        self.ui.setupUi(self)

        self.bridge        = MqttBridge()
        self.modo          = "AUTO"
        self._pisca_estado = False

        self._timer_pisca = QTimer()
        self._timer_pisca.timeout.connect(self._tick_pisca)

        # [vermelho, amarelo, verde] — mesma ordem dos labels do tela.py
        self.leds = [
            [self.ui.lblS1Vermelho, self.ui.lblS1Amarelo, self.ui.lblS1Verde],
            [self.ui.lblS2Vermelho, self.ui.lblS2Amarelo, self.ui.lblS2Verde],
            [self.ui.lblS3Vermelho, self.ui.lblS3Amarelo, self.ui.lblS3Verde],
            [self.ui.lblS4Vermelho, self.ui.lblS4Amarelo, self.ui.lblS4Verde],
            [self.ui.lblS5Vermelho, self.ui.lblS5Amarelo, self.ui.lblS5Verde],
        ]

        self._conectar_sinais()
        self._conectar_mqtt()
        self._apagar_todos()

    # ── Inicialização ─────────────────────────────────────────
    def _conectar_sinais(self):
        self.ui.btnPedestre.clicked.connect(self._cmd_pedestre)
        self.ui.btnAmareloPiscante.clicked.connect(self._cmd_pisca)
        self.bridge.sinal_mensagem.connect(self._processar_mensagem)
        self.bridge.sinal_conexao.connect(self._atualizar_conexao)

    def _conectar_mqtt(self):
        self._log("Conectando ao broker MQTT...")
        self.bridge.conectar(MQTT_BROKER, MQTT_PORT)

    # ── Botões ────────────────────────────────────────────────
    def _cmd_pedestre(self):
        self.bridge.publicar(TOPIC_PEDESTRE, "1")
        self._log("Pedestre acionado pelo supervisório")

    def _cmd_pisca(self):
        if self.modo == "PISCA":
            self.modo = "AUTO"
            self._timer_pisca.stop()
            self.bridge.publicar(TOPIC_AMARELO, "0")
            self.ui.btnAmareloPiscante.setText("Amarelo Piscante")
            self._log("Modo AUTO restaurado")
            self._apagar_todos()
        else:
            self.modo = "PISCA"
            self._pisca_estado = False
            self._timer_pisca.start(500)
            self.bridge.publicar(TOPIC_AMARELO, "1")
            self.ui.btnAmareloPiscante.setText("▶ Pisca ATIVO")
            self._log("Modo Amarelo Piscante ativado")

    def _tick_pisca(self):
        self._pisca_estado = not self._pisca_estado
        for leds in self.leds:
            leds[0].setStyleSheet(COR_VERM_OFF)
            leds[2].setStyleSheet(COR_VERDE_OFF)
            leds[1].setStyleSheet(COR_AMAR_ON if self._pisca_estado else COR_AMAR_OFF)

    # ── Recebe JSON do ESP32 e atualiza LEDs ──────────────────
    def _processar_mensagem(self, payload):
        self._log(f"ESP32: {payload}")

        if self.modo == "PISCA":
            return

        try:
            data = json.loads(payload)
        except json.JSONDecodeError:
            self._log("⚠ Payload inválido (não é JSON)")
            return

        # ESP32 envia: {"semaforo1":"verde","semaforo2":"vermelho",...}
        chaves = ["semaforo1", "semaforo2", "semaforo3", "semaforo4", "semaforo5"]
        cores  = [data.get(k, "vermelho") for k in chaves]

        self._atualizar_leds(cores)
        self._atualizar_label_estagio(cores)

    def _atualizar_leds(self, cores):
        for i, cor in enumerate(cores):
            lv, la, lg = self.leds[i]
            lv.setStyleSheet(COR_VERM_ON  if cor == "vermelho" else COR_VERM_OFF)
            la.setStyleSheet(COR_AMAR_ON  if cor == "amarelo"  else COR_AMAR_OFF)
            lg.setStyleSheet(COR_VERDE_ON if cor == "verde"    else COR_VERDE_OFF)

    def _atualizar_label_estagio(self, cores):
        if cores[0] == "verde"   and cores[1] == "verde":
            self.ui.lblEstagio.setText("Estágio: 0  |  S1+S2 verde")
        elif cores[0] == "amarelo" and cores[1] == "verde":
            self.ui.lblEstagio.setText("Estágio: 1  |  Transição S1 amarelo")
        elif cores[0] == "vermelho" and cores[1] == "verde" and cores[2] == "verde":
            self.ui.lblEstagio.setText("Estágio: 2  |  S2+S3+S5 verde")
        elif cores[0] == "amarelo" and cores[1] == "amarelo":
            self.ui.lblEstagio.setText("Estágio: 3  |  Transição amarelo")
        elif cores[3] == "verde"   and cores[4] == "verde":
            self.ui.lblEstagio.setText("Estágio: 4  |  S4+S5 verde")
        elif all(c == "vermelho" for c in cores):
            self.ui.lblEstagio.setText("Estágio: PEDESTRE  |  Todos vermelho")
        elif all(c == "amarelo" for c in cores):
            self.ui.lblEstagio.setText("Estágio: PISCA  |  Todos amarelo")

    # ── Conexão ───────────────────────────────────────────────
    def _atualizar_conexao(self, ok):
        if ok:
            self.ui.lblBroker.setText(f"Broker: {MQTT_BROKER} ✓")
            self.ui.lblBroker.setStyleSheet("color: green; font-weight: bold;")
            self._log(f"✓ Conectado ao broker {MQTT_BROKER}:{MQTT_PORT}")
        else:
            self.ui.lblBroker.setText("Broker: Desconectado ✗")
            self.ui.lblBroker.setStyleSheet("color: red; font-weight: bold;")
            self._log("✗ Broker desconectado")

    # ── Utilitários ───────────────────────────────────────────
    def _apagar_todos(self):
        for leds in self.leds:
            leds[0].setStyleSheet(COR_VERM_OFF)
            leds[1].setStyleSheet(COR_AMAR_OFF)
            leds[2].setStyleSheet(COR_VERDE_OFF)

    def _log(self, msg):
        hora = QDateTime.currentDateTime().toString("hh:mm:ss")
        self.ui.txtLog.appendPlainText(f"[{hora}] {msg}")


# ─────────────────────────────────────────────────────────────
#  ENTRY POINT
# ─────────────────────────────────────────────────────────────
if __name__ == "__main__":
    app = QApplication(sys.argv)
    janela = Supervisorio()
    janela.show()
    sys.exit(app.exec_())