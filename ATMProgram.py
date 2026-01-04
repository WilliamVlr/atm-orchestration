import json
import requests
import paho.mqtt.client as mqtt
import time
import re

# --- KONFIGURASI ---
BACKEND_URL = "http://localhost:80/atmsimulator"
MQTT_BROKER = "192.168.18.150"
MQTT_PORT = 1883

MQTT_USER = "root"
MQTT_PASS = "qwer"

# TOPICS
TOPIC_INPUT_TEXT = "atm/text/output"
TOPIC_INPUT_KEYPAD = "atm/keypad"
TOPIC_OUTPUT_TEXT = "atm/text/input"
TOPIC_WARN = "atm/session"


class ATMController:
    def __init__(self):
        self.client = mqtt.Client()

        self.client.username_pw_set(MQTT_USER, MQTT_PASS)

        self.client.on_connect = self.on_connect
        self.client.on_message = self.on_message

        # SESSION DATA
        self.session = {
            "nomorKartu": None,
            "pin": None,
            "temp_rekening_tujuan": None,
            "status": None,
            "saldo":None,
            "nomorRekening": None,
            "jumlahTransfer": None
        }
        
        # STATE MACHINE
        # States: LOGIN_CARD -> LOGIN_PIN -> MAIN_MENU 
        # -> TRANSFER_REK -> TRANSFER_SALDO -> TARIK_SALDO 
        # -> RESULT_VIEW (State baru buat nunggu user baca)
        self.state = "AWAL_MULAI" 

    def start(self):
        print(f"[*] Menghubungkan ke MQTT Broker {MQTT_BROKER}...")
        try:
            self.client.connect(MQTT_BROKER, MQTT_PORT, 60)
            self.client.loop_forever()
        except Exception as e:
            print(f"[!] Gagal konek MQTT: {e}")

    def on_connect(self, client, userdata, flags, rc):
        print(f"[+] Terhubung! (RC: {rc})")
        # Subscribe ke kedua input
        client.subscribe([(TOPIC_INPUT_TEXT, 0), (TOPIC_INPUT_KEYPAD, 0)])
        
        # Pesan Awal
        

    def on_message(self, client, userdata, msg):
        try:
            payload = msg.payload.decode().strip()
            payload = self.convert_ejaan_to_digit(payload)  # Konversi ejaan ke digit (tambahan)
            payload = payload.replace(" puluh","0")  # Ganti kata " puluh" jadi 0 biar bisa diparse angka (tambahan)
            payload = payload.replace(" ratus","00")  # Ganti kata "ratus" jadi 00 biar bisa diparse angka (tambahan)
            payload = payload.replace(" ribu","000")  # Ganti kata "ribu" jadi 000 biar bisa diparse angka
            source_topic = msg.topic

            if source_topic == TOPIC_INPUT_KEYPAD:
                try:
                    # Coba parse string jadi Dictionary
                    data_json = json.loads(payload)
                    
                    # Ambil valuenya. Pakai str() biar jadi string "123456"
                    # Karena logic bawah lu butuh .isdigit() (yg cuma ada di string)
                    if "input" in data_json:
                        payload = str(data_json["input"])
                        timestamp = data_json.get("timestamp")
                    
                except json.JSONDecodeError:
                    # Kalau gagal parse JSON, berarti dia kirim angka mentah biasa
                    # Fallback ke raw_payload
                    print("[!] Warn: Keypad ngirim Raw Text (Bukan JSON)")
            elif source_topic == TOPIC_INPUT_TEXT:
                if(self.state == "LOGIN_CARD" or self.state == "LOGIN_PIN" or self.state == "TRANSFER_REK" or self.state == "TRANSFER_SALDO" or self.state == "TARIK_SALDO"):
                    # payload = payload.replace(" ","")  # Hapus spasi di input kartu/pin
                    payload = re.sub(r'\D', '', payload)

            print(f"\n[>] Input ({source_topic}): {payload}")
            payload = payload.replace("-","")

            # --- 1. GLOBAL VALIDATION ---/
            
            # Cek Empty / Malformed
            if not payload:
                self.publish_output("Input tidak jelas/kosong. Silahkan ulangi.")
                return

            # Cek Panic Word (Safety First)
            if "tolong" in payload.lower():
                warn_message = {
                    "event": "HAND_OPEN",
                    "message": f"WARNING: NASABAH MINTA TOLONG",
                    "timestamp": int(time.time())
                }
                payload_message = json.dumps(warn_message)
                self.client.publish(TOPIC_WARN, payload_message)
                self.publish_output("Sistem mendeteksi bahaya. Otoritas telah dihubungi.")
                # Opsional: Bisa langsung logout atau lock system
                return

            # Cek Keypad (Harus Angka) - Opsional kalau mau strict
            # if source_topic == TOPIC_INPUT_KEYPAD and not payload.isdigit():
            #      self.publish_output("Error: Keypad hanya menerima angka!")
            #      return
            
            if(self.session["status"] == "BLOCKED"):
                self.publish_output("Rekening terblokir, silahkan coba menggunakan rekening lain")
                self.reset_session()
                return 

            # --- 2. PROCESS STATE ---
            payload = payload.lower()  # Normalize ke lowercase
            self.process_state(payload)

        except Exception as e:
            print(f"[!] Error handling message: {e}")
            self.publish_output("Terjadi kesalahan sistem internal.")

    def publish_output(self, message):
        self.client.publish(TOPIC_OUTPUT_TEXT, message)
        print(f"[<] Output: {message}")

    def reset_session(self):
        """Logout dan bersihkan memori"""
        self.session = {
            "nomorKartu": None,
            "pin": None,
            "temp_rekening_tujuan": None,
            "status": None,
            "saldo":None,
            "nomorRekening": None,
            "jumlahTransfer": None
        }
        self.state = "LOGIN_CARD"
        self.publish_output("Anda telah keluar.\nSilahkan masukkan Nomor Kartu untuk mulai baru:")

    # --- BRAIN LOGIC (STATE MACHINE) ---
    def process_state(self, input_text):
        
        if(input_text == "mulai"):
            self.state = "LOGIN_CARD"
            self.publish_output("Selamat Datang di ATM Tunanetra")
            self.publish_output("Silahkan sebutkan Nomor Kartu Anda:")
            return
            
        
        # 1. State: Login Kartu
        if self.state == "LOGIN_CARD":
            if(input_text == "cancel"):
                self.reset_session()
            elif(not input_text.isdigit()):
               self.publish_output("Nomor Kartu harus angka!, sebutkan ulang Nomor Kartu")
            else:
                self.session["nomorKartu"] = input_text
                self.state = "LOGIN_PIN"
                self.publish_output("Nomor Kartu diterima.\nMasukkan PIN dari keypad:")
        
        # 2. State: Login PIN
        elif self.state == "LOGIN_PIN":
            if(input_text == "cancel"):
                self.reset_session()
            elif(not input_text.isdigit()):
                self.publish_output("PIN harus angka!, masukkan ulang PIN")
            else:
                self.session["pin"] = input_text
                res = self.do_get_rekening()
                if(res):
                    
                    self.state = "MAIN_MENU"
                    self.show_menu()
                else:
                    self.publish_output("Backend sedang bermasalah, mohon untuk tidak memakai ATM ini")
                    self.reset_session()

        # 3. State: Menu Utama
        elif self.state == "MAIN_MENU":
            if input_text == "1" or "saldo" in input_text or input_text == "satu": # Cek Saldo
                self.do_cek_saldo()
            elif input_text == "2" or "transfer" in input_text or input_text == "dua": # Transfer
                self.state = "TRANSFER_REK"
                self.publish_output("sebutkan Nomor Rekening Tujuan:")
            elif input_text == "3" or "tarik" in input_text or input_text == "tiga" or "tunai" in input_text: # Tarik Tunai
                self.state = "TARIK_SALDO"
                self.publish_output("sebutkan Nominal Tarik Tunai:")
            elif input_text == "4" or "luar" in input_text or input_text == "empat": # Keluar
                end_session_message = {
                    "event": "session_end",
                    "timestamp": int(time.time())
                }
                payload_message = json.dumps(end_session_message)
                self.client.publish(TOPIC_WARN, payload_message)
                self.reset_session()
            elif input_text == "cancel":
                self.show_menu()
            else:
                self.publish_output("Pilihan salah, coba ulangin")
                self.show_menu()

        # 4. State: Transfer (Input Rekening)
        elif self.state == "TRANSFER_REK":
            if(input_text == "cancel"):
                self.state = "MAIN_MENU"
                self.publish_output("Balik ke menu utama.")
                self.show_menu()
                return
            elif(not input_text.isdigit()):
               self.publish_output("Rekening harus angka!, sebutkan ulang Nomor Rekening")
            else:
                self.session["temp_rekening_tujuan"] = input_text
                self.state = "TRANSFER_SALDO"
                saldo = self.session["saldo"]
                self.publish_output(f"Tujuan: {self.convert_digit_to_ejaan(input_text)} Saldo anda: {saldo} rupiah sebutkan Nominal Transfer:") #(tambahan)

        # 5. State: Transfer (Input Nominal & Eksekusi)
        elif self.state == "TRANSFER_SALDO":
            if(input_text == "cancel"):
                self.state = "MAIN_MENU"
                self.publish_output("Balik ke menu utama.")
                self.show_menu()
                return
            elif not input_text.isdigit():
                self.publish_output("Nominal harus angka! sebutkan ulang:")
                return
            else:
                self.session["jumlahTransfer"] = input_text
                nomorRekeningTujuan = self.session["temp_rekening_tujuan"]
                saldo = self.session["saldo"]
                self.state = "KONFIRMASI_TRANSFER_SALDO"
                self.publish_output(f"Konfirmasi transfer ke nomor rekening {self.convert_digit_to_ejaan(nomorRekeningTujuan)} sejumlah {input_text} Konformasi transfer (ya/tidak)") #(tambahan)
                
            
        elif self.state == "KONFIRMASI_TRANSFER_SALDO":
            if(input_text == "cancel"):
                self.state = "MAIN_MENU"
                self.publish_output("Balik ke menu utama.")
                self.show_menu()
                return
            elif not "ya" in input_text and not "tidak" in input_text:
                self.publish_output("Konfirmasi harus ya/tidak")
                return
            elif "tidak" in input_text:
                self.publish_output("Transfer dibatalkan")
                self.state = "MAIN_MENU"
                self.publish_output("Balik ke menu utama.")
                self.show_menu()
            else:
                self.do_transfer(self.session["jumlahTransfer"])

        # 6. State: Tarik Tunai (Input Nominal & Eksekusi)
        elif self.state == "TARIK_SALDO":
            if(input_text == "cancel"):
                self.state = "MAIN_MENU"
                self.publish_output("Balik ke menu utama.")
                self.show_menu()
                return
            elif not input_text.isdigit():
                self.publish_output("Nominal harus angka! sebutkan ulang:")
                return
            else:
                self.session["jumlahTransfer"] = input_text
                saldo = self.session["saldo"]
                self.state = "KONFIRMASI_TARIK_SALDO"
                self.publish_output(f"Saldo anda {saldo}.\nKonfirmasi tarik saldo sejumlah {input_text},\nKonformasi transfer (ya/tidak)")

        elif self.state == "KONFIRMASI_TARIK_SALDO":
            if(input_text == "cancel"):
                self.state = "MAIN_MENU"
                self.publish_output("Balik ke menu utama.")
                self.show_menu()
                return
            elif not "ya" in input_text and not "tidak" in input_text:
                self.publish_output("Konfirmasi harus ya/tidak")
                return
            elif "tidak" in input_text:
                self.publish_output("Tarik saldo dibatalkan")
                self.state = "MAIN_MENU"
                self.publish_output("Balik ke menu utama.")
                self.show_menu()
            else:
                self.do_tarik_tunai(self.session["jumlahTransfer"])
        

        # 7. State: MENAMPILKAN HASIL (Baru)
        # Apapun inputnya, dia akan balik ke menu utama
        elif self.state == "RESULT_VIEW":
            self.state = "MAIN_MENU"
            self.show_menu()

    def show_menu(self):
        menu = (
            "MENU UTAMA, "
            "1 Cek Saldo, "
            "2 Transfer, "
            "3 Tarik Tunai, "
            "4 Keluar, "
            "Pilih satu sampai empat:"
        )
        self.publish_output(menu)

    def convert_digit_to_ejaan(self, nomorRekening):
        """
        Helper: Mengonversi nomor rekening menjadi ejaan terbilang per digit.
        Contoh: "120" -> "satu dua nol"
        """
        norek_str = str(nomorRekening)

        map_angka = {
            '0': 'nol',
            '1': 'satu',
            '2': 'dua',
            '3': 'tiga',
            '4': 'empat',
            '5': 'lima',
            '6': 'enam',
            '7': 'tujuh',
            '8': 'delapan',
            '9': 'sembilan'
        }

        hasil_ejaan = [map_angka[digit] for digit in norek_str if digit in map_angka]

        return " ".join(hasil_ejaan)

    def convert_ejaan_to_digit(self, text):
        """
        Helper: Mengonversi ejaan terbilang kembali menjadi string angka digit.
        Contoh: "satu dua kosong" -> "120"
        """
        if not text:
            return ""
        
        map_ejaan = {
            'nol': '0',
            'kosong': '0', # Sinonim umum untuk 0
            'satu': '1',
            'dua': '2',
            'tiga': '3',
            'empat': '4',
            'lima': '5',
            'enam': '6',
            'tujuh': '7',
            'delapan': '8',
            'sembilan': '9'
        }

        # \b utk word boundary
        pattern = r'\b(' + '|'.join(map_ejaan.keys()) + r')\b'

        def replace_match(match):
            # Ambil kata yang ditemukan, ubah ke lowercase, lalu cari digitnya
            word = match.group(0).lower()
            return map_ejaan.get(word, word)

        result = re.sub(pattern, replace_match, text.lower(), flags=re.IGNORECASE)

        return result

    # --- API ACTIONS ---

    def do_get_rekening(self):
        url = f"{BACKEND_URL}/get-rekening"
        payload = {
            "nomorKartu": self.session["nomorKartu"],
            "pin": self.session["pin"]
        }
        res = self.hit_api(url, payload)
        if res:
            self.session["nomorRekening"] = res.get("nomorRekening",None)
            self.session["saldo"] = res.get("saldo", None)
            self.session["status"] = res.get("status", None)
            return True
        else:
            # Kalau error, hit_api sudah handle error message, tapi state tetap kita pause biar user baca errornya
            if(self.state == "LOGIN_CARD" or self.state == "LOGIN_PIN"):
                self.publish_output("masuk sini dong")
                self.state = "LOGIN_CARD"
                self.publish_output("Silahkan masukkan ulang Nomor Kartu Anda:")
                return False
            else:
                self.state = "MAIN_MENU"
                self.publish_output("Ketik apapun untuk kembali")
                self.show_menu()
                return False


    def do_cek_saldo(self):
        self.publish_output("Memeriksa saldo...") # Feedback loading
        
        if(self.session["saldo"] == None):
            getRekening = self.do_get_rekening()
            self.state = "MAIN_MENU" # PAUSE STATE
            if(getRekening):
                saldo = self.session["saldo"]
                self.publish_output(f"Sisa Saldo: {saldo} rupiah")
            else:
                self.publish_output("Gagal Cek Saldo ")
        else:
            saldo = self.session["saldo"]
            self.publish_output(f"Sisa Saldo: {saldo} rupiah")
        self.show_menu()

    def do_transfer(self, nominal):
        self.publish_output("Memproses transfer...")
        
        url = f"{BACKEND_URL}/transfer-rekening"
        payload = {
            "nomorKartu": self.session["nomorKartu"],
            "pin": self.session["pin"],
            "nomorRekeningTujuan": self.session["temp_rekening_tujuan"],
            "saldo": int(nominal)
        }
        
        res = self.hit_api(url, payload)
        
        # Bersihkan temp data
        self.session["temp_rekening_tujuan"] = None
        
        self.state = "MAIN_MENU" # PAUSE STATE
        if res:
            # Respon dari Java biasanya object rekening pengirim (saldo sisa)
            sisa_saldo = res.get("saldo", 0)
            self.session["saldo"] = sisa_saldo  # Update saldo di session
            self.publish_output(f"Transfer BERHASIL! Sisa Saldo Anda: {sisa_saldo}")
        else:
            self.publish_output("Transfer GAGAL.")
        self.show_menu()

    def do_tarik_tunai(self, nominal):
        self.publish_output("Memproses penarikan...")
        
        # Pastikan Endpoint ini ada di Spring Boot (/tarik-saldo)
        # Kalau belum ada, sesuaikan URL-nya
        url = f"{BACKEND_URL}/tarik-saldo" 
        payload = {
            "nomorKartu": self.session["nomorKartu"],
            "pin": self.session["pin"],
            "saldo": int(nominal)
        }
        
        res = self.hit_api(url, payload)
        
        self.state = "MAIN_MENU" # PAUSE STATE
        if res:
            sisa_saldo = res.get("saldo", 0)
            self.session["saldo"] = sisa_saldo  # Update saldo di session
            self.publish_output(f"Tarik Tunai BERHASIL! Silahkan ambil uang Anda.\nSisa Saldo: {sisa_saldo} rupiah")
        else:
            self.publish_output("Tarik Tunai GAGAL.")
        self.show_menu()

    def hit_api(self, url, payload):
        """Helper nembak API + Unwrapping ResponseSchema"""
        try:
            r = requests.post(url, json=payload)
            
            # Cek status code HTTP dulu (kalo server mati 500, not found 404)
            if r.status_code != 200:
                print(f"[!] HTTP Error: {r.status_code}")
                self.publish_output(f"System Error (HTTP {r.status_code})")
                return None

            data = r.json()
            
            # Cek Logic Error Code dari Java
            if data.get("errorCode") == "ERR-000": # Sesuaikan dengan Constant.CODE_SUCCESS
                return data.get("outputResult")
            elif(data.get("errorCode") == "ERR-500"):
                self.publish_output(f"PIN Salah, silahkan ulangi PIN (PIN salah 3 kali akan memblokir kartu selama 1 menit)")
                return None
            elif(data.get("errorCode")=="INT-110" and "kartu" in data.get("errorMessage")):
                self.publish_output(f"Kartu sedang terblokir, Silahkan coba lagi beberapa saat")
            elif(data.get("errorCode")=="INT-110" and "rekening" in data.get("errorMessage")):
                self.publish_output(f"Rekening sedang terblokir, Silahkan coba lagi beberapa saat")
            elif(data.get("errorCode")=="ERR-104"):
                error =data.get("errorMessage", "Data tidak ditemukan")
                self.publish_output(f"{error}")
                return None
            else:
                error =data.get("errorMessage", "Data tidak ditemukan")
                self.publish_output(f"Transaksi Ditolak: {error}")
                return None
                
        except requests.exceptions.ConnectionError:
            self.publish_output("Gagal terhubung ke Server ATM (Backend Down).")
            return None
        except Exception as e:
            self.publish_output(f"Error Aplikasi: {str(e)}")
            print(f"[!] Exception: {e}")
            return None

if __name__ == "__main__":
    app = ATMController()
    app.start()