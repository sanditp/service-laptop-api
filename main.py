import os
import json
import smtplib
import threading
import urllib.request
import urllib.error
from datetime import datetime
from pathlib import Path
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

from kivy.app import App
from kivy.clock import Clock
from kivy.core.window import Window
from kivy.graphics import Color, RoundedRectangle
from kivy.lang import Builder
from kivy.metrics import dp
from kivy.properties import BooleanProperty, ListProperty, StringProperty
from kivy.uix.boxlayout import BoxLayout
from kivy.uix.button import Button
from kivy.uix.image import Image
from kivy.uix.label import Label
from kivy.uix.popup import Popup
from kivy.uix.screenmanager import Screen, ScreenManager, SlideTransition
from kivy.uix.scrollview import ScrollView
from kivy.uix.textinput import TextInput
from kivy.utils import escape_markup

# Mengatur ukuran jendela menyerupai layar smartphone
Window.size = (360, 700)
Window.clearcolor = (0.92, 0.94, 0.97, 1)
Window.softinput_mode = 'below_target'

# Konfigurasi path aplikasi (agar tetap berjalan dari folder mana pun)
APP_DIR = os.path.dirname(os.path.abspath(__file__))
SMTP_SENDER = os.environ.get('SMTP_SENDER', 'aplikasiservice.sandi@gmail.com')
SMTP_APP_PASSWORD = os.environ.get('SMTP_APP_PASSWORD', '')
ADMIN_EMAIL = os.environ.get('ADMIN_EMAIL', 'sasapratama05@gmail.com')
API_BASE_URL = os.environ.get('SERVICE_API_URL', '').rstrip('/')
API_TOKEN = ''
API_USERNAME = ''
API_ROLE = 'user'

def api_request(path, method='GET', payload=None, token=None):
    if not API_BASE_URL:
        raise RuntimeError('SERVICE_API_URL belum diatur. Aplikasi tidak memiliki mode demo/offline.')
    url = API_BASE_URL + '/api/' + path.lstrip('/')
    raw = None if payload is None else json.dumps(payload).encode('utf-8')
    headers = {'Accept': 'application/json'}
    if raw is not None: headers['Content-Type'] = 'application/json'
    auth = API_TOKEN if token is None else token
    if auth: headers['Authorization'] = 'Bearer ' + auth
    req = urllib.request.Request(url, data=raw, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=12) as response:
            result = json.loads(response.read().decode('utf-8'))
    except urllib.error.HTTPError as exc:
        try: detail = json.loads(exc.read().decode('utf-8')).get('message', 'Permintaan ditolak')
        except Exception: detail = f'HTTP {exc.code}'
        raise RuntimeError(detail) from exc
    except (urllib.error.URLError, TimeoutError) as exc:
        raise RuntimeError('Server API tidak dapat dihubungi: ' + str(exc)) from exc
    if not result.get('ok'): raise RuntimeError(result.get('message', 'API gagal'))
    return result

# Tema warna untuk kartu banner promo & voucher
PROMO_THEMES = {
    'sunset': {
        'bg': [0.86, 0.22, 0.27, 1],
        'accent': [0.98, 0.56, 0.16, 1],
        'chip': [1, 0.92, 0.86, 1],
        'chip_text': [0.75, 0.16, 0.18, 1],
    },
    'ocean': {
        'bg': [0.08, 0.34, 0.68, 1],
        'accent': [0.16, 0.72, 0.92, 1],
        'chip': [0.88, 0.96, 1, 1],
        'chip_text': [0.06, 0.30, 0.60, 1],
    },
    'emerald': {
        'bg': [0.06, 0.48, 0.34, 1],
        'accent': [0.22, 0.82, 0.56, 1],
        'chip': [0.88, 1, 0.93, 1],
        'chip_text': [0.05, 0.40, 0.28, 1],
    },
    'royal': {
        'bg': [0.36, 0.16, 0.68, 1],
        'accent': [0.72, 0.34, 0.92, 1],
        'chip': [0.95, 0.90, 1, 1],
        'chip_text': [0.32, 0.12, 0.60, 1],
    },
}

STATUS_COLORS = {
    'Menunggu Verifikasi': [0.90, 0.54, 0.08, 1],
    'Proses Pengerjaan': [0.14, 0.50, 0.86, 1],
    'Selesai': [0.09, 0.64, 0.38, 1],
    'Ditolak': [0.86, 0.20, 0.26, 1],
}

_last_good_data = None


def waktu_sekarang():
    return datetime.now().strftime('%d/%m %H:%M')


def muat_data():
    """Ambil state bersama dari MySQL melalui PHP API. Tidak ada fallback demo."""
    global _last_good_data
    result = api_request('state', 'GET')
    data = result.get('data') or {}
    data.setdefault('users', {})
    data.setdefault('admins', {})
    for key in ('promos', 'orders', 'messages', 'service_resi'):
        data.setdefault(key, [] if key != 'service_resi' else {})
    _last_good_data = data
    return json.loads(json.dumps(data))


def simpan_data(data):
    """Simpan perubahan ke server; kegagalan API ditampilkan, tidak disimpan lokal."""
    global _last_good_data
    payload = {k: data.get(k, default) for k, default in {
        'promos': [], 'orders': [], 'messages': [], 'service_resi': {}
    }.items()}
    api_request('state', 'PUT', {'data': payload})
    _last_good_data = json.loads(json.dumps(data))


# ==========================================
# 1. HALAMAN LOGIN (USER & ADMIN)
# ==========================================
class LoginScreen(Screen):
    login_role = StringProperty('user')

    def __init__(self, **kwargs):
        super(LoginScreen, self).__init__(**kwargs)
        self.loading_popup = None
        self.label_loading_status = None
        self.target_screen = 'dashboard'

    def pilih_role(self, role):
        self.login_role = role
        self.ids.pesan_status.text = ''
        if role == 'admin':
            self.ids.role_hint.text = 'Masuk menggunakan akun admin terdaftar di server'
            self.ids.role_hint.color = (0.95, 0.72, 0.20, 1)
        else:
            self.ids.role_hint.text = 'Silakan masuk ke akun pelanggan Anda'
            self.ids.role_hint.color = (0.12, 0.16, 0.24, 1)

    def cek_login(self):
        global API_TOKEN, API_USERNAME, API_ROLE
        username = self.ids.username_input.text.strip()
        password = self.ids.password_input.text
        label_status = self.ids.pesan_status
        if not username or not password:
            label_status.text = 'Username dan password wajib diisi!'
            return
        try:
            result = api_request('login', 'POST', {'username': username, 'password': password}, token='')
            role = result['user']['role']
            if role != self.login_role:
                label_status.text = 'Jenis akun tidak sesuai tab yang dipilih.'
                return
            API_TOKEN = result['token']
            API_USERNAME = username
            API_ROLE = role
            app = App.get_running_app()
            app.current_user = username
            app.current_role = role
            self.target_screen = 'admin_dashboard' if role == 'admin' else 'dashboard'
            label_status.text = ''
            self.tampilkan_loading_keren('AUTENTIKASI ADMIN' if role == 'admin' else 'AUTENTIKASI AKUN')
            Clock.schedule_once(self.tahap_dua_loading, 0.5)
            Clock.schedule_once(self.tahap_tiga_loading, 1.0)
            Clock.schedule_once(self.proses_masuk_dashboard, 1.5)
        except Exception as exc:
            label_status.text = str(exc)

    def tampilkan_loading_keren(self, judul='AUTENTIKASI AKUN'):
        layout_loading = BoxLayout(orientation='vertical', padding=20, spacing=12)
        layout_loading.add_widget(Label(
            text=f'[b]{judul}[/b]',
            markup=True,
            font_size='17sp',
            halign='center',
            valign='middle',
            color=(0.15, 0.55, 0.85, 1),
            size_hint_y=None,
            height=dp(30),
        ))
        self.label_loading_status = Label(
            text='Menghubungkan ke server lokal...',
            font_size='13sp',
            halign='center',
            valign='middle',
            color=(0.3, 0.3, 0.35, 1),
        )
        layout_loading.add_widget(self.label_loading_status)

        self.loading_popup = Popup(
            title='Mohon Tunggu',
            title_color=(0.2, 0.2, 0.2, 1),
            content=layout_loading,
            size_hint=(None, None),
            size=(dp(300), dp(180)),
            auto_dismiss=False,
            separator_color=(0.1, 0.7, 0.5, 1),
            background='',
            background_color=(1, 1, 1, 1),
        )
        self.loading_popup.open()

    def tahap_dua_loading(self, dt):
        if self.label_loading_status:
            self.label_loading_status.text = 'Memverifikasi data pengguna...'
            self.label_loading_status.color = (0.9, 0.5, 0.1, 1)

    def tahap_tiga_loading(self, dt):
        if self.label_loading_status:
            tujuan = 'Panel Admin' if self.target_screen == 'admin_dashboard' else 'Dashboard'
            self.label_loading_status.text = f'Login Berhasil! Memuat {tujuan}...'
            self.label_loading_status.color = (0.1, 0.7, 0.4, 1)

    def proses_masuk_dashboard(self, dt):
        if self.loading_popup:
            self.loading_popup.dismiss()
        self.ids.username_input.text = ''
        self.ids.password_input.text = ''
        self.manager.transition = SlideTransition(direction='left')
        self.manager.current = self.target_screen


# ==========================================
# 2. HALAMAN DAFTAR AKUN (REGISTER)
# ==========================================
class RegisterScreen(Screen):
    def proses_daftar(self):
        new_user = self.ids.reg_username.text.strip()
        new_pass = self.ids.reg_password.text
        status_label = self.ids.reg_status
        if not new_user or not new_pass:
            status_label.text = 'Username dan password wajib diisi!'
            status_label.color = (0.9, 0.2, 0.3, 1)
            return
        try:
            api_request('register', 'POST', {'username': new_user, 'password': new_pass}, token='')
            status_label.text = 'Akun berhasil dibuat di server. Silakan login.'
            status_label.color = (0.1, 0.7, 0.4, 1)
            self.ids.reg_username.text = ''
            self.ids.reg_password.text = ''
            Clock.schedule_once(self.pindah_ke_login, 1.3)
        except Exception as exc:
            status_label.text = str(exc)
            status_label.color = (0.9, 0.2, 0.3, 1)

    def pindah_ke_login(self, dt):
        self.ids.reg_status.text = ''
        self.manager.transition = SlideTransition(direction='right')
        self.manager.current = 'login'


# ==========================================
# 3. KARTU PROMO & BERANDA USER
# ==========================================
class PromoBannerCard(BoxLayout):
    bg_color = ListProperty([0.86, 0.22, 0.27, 1])
    accent_color = ListProperty([0.98, 0.56, 0.16, 1])
    chip_color = ListProperty([1, 0.92, 0.86, 1])
    chip_text_color = ListProperty([0.75, 0.16, 0.18, 1])
    badge_text = StringProperty('HOT DEAL')
    diskon_tag = StringProperty('20% OFF')
    judul_text = StringProperty('')
    subjudul_text = StringProperty('')
    harga_normal_text = StringProperty('')
    harga_promo_text = StringProperty('')
    masa_berlaku_text = StringProperty('')
    kode_text = StringProperty('')

    def __init__(self, promo_data, **kwargs):
        self.promo_data = promo_data
        tema = PROMO_THEMES.get(promo_data.get('tema', 'sunset'), PROMO_THEMES['sunset'])
        super(PromoBannerCard, self).__init__(**kwargs)
        self.bg_color = tema['bg']
        self.accent_color = tema['accent']
        self.chip_color = tema['chip']
        self.chip_text_color = tema['chip_text']
        self.badge_text = promo_data.get('badge', 'PROMO')
        self.diskon_tag = promo_data.get('diskon_tag', 'HEMAT')
        self.judul_text = promo_data.get('judul', '')
        self.subjudul_text = promo_data.get('subjudul', '')
        self.harga_normal_text = promo_data.get('harga_normal', '')
        self.harga_promo_text = promo_data.get('harga_promo', '')
        self.masa_berlaku_text = promo_data.get('masa_berlaku', 'Terbatas')
        self.kode_text = promo_data.get('kode', '-')

    def ambil_promo(self):
        app = App.get_running_app()
        p = self.promo_data
        detail = f'{p.get("deskripsi", "")}\n\nKode Promo: {p.get("kode", "-")}'
        if p.get('harga_promo'):
            detail += f'\nHarga Spesial: {p["harga_promo"]}'
        app.tampilkan_popup(
            p.get('judul', 'Promo Spesial'),
            detail,
            harga=p.get('harga_promo', ''),
            kode_promo=p.get('kode', ''),
        )


class VoucherCard(BoxLayout):
    stub_color = ListProperty([0.86, 0.22, 0.27, 1])
    diskon_text = StringProperty('20%')
    judul_text = StringProperty('')
    kode_text = StringProperty('')

    def __init__(self, promo_data, **kwargs):
        self.promo_data = promo_data
        tema = PROMO_THEMES.get(promo_data.get('tema', 'sunset'), PROMO_THEMES['sunset'])
        super(VoucherCard, self).__init__(**kwargs)
        self.stub_color = tema['bg']
        self.diskon_text = promo_data.get('diskon_tag', 'PROMO')
        self.judul_text = promo_data.get('judul', '')
        self.kode_text = promo_data.get('kode', '-')

    def pakai_voucher(self):
        app = App.get_running_app()
        p = self.promo_data
        detail = f'{p.get("deskripsi", "")}\n\nVoucher aktif: {p.get("kode", "-")}'
        app.tampilkan_popup(
            p.get('judul', 'Voucher Promo'),
            detail,
            harga=p.get('harga_promo', ''),
            kode_promo=p.get('kode', ''),
        )


class BerandaContentWidget(BoxLayout):
    def __init__(self, **kwargs):
        super(BerandaContentWidget, self).__init__(**kwargs)
        self.auto_slide_event = None
        self.last_promo_sig = ''
        Clock.schedule_once(lambda dt: self.inisialisasi(), 0)

    def inisialisasi(self):
        app = App.get_running_app()
        uname = app.current_user if app.current_user else 'Pelanggan'
        self.ids.greeting_label.text = f'Halo, {uname}!'
        self.segarkan_data(force=True)
        self.mulai_timer()

    def mulai_timer(self):
        self.hentikan_timer()
        self.auto_slide_event = Clock.schedule_interval(self.slide_berikutnya, 4.5)

    def hentikan_timer(self):
        if self.auto_slide_event is not None:
            self.auto_slide_event.cancel()
            self.auto_slide_event = None

    def segarkan_data(self, force=False):
        data = muat_data()
        promos = data.get('promos', [])
        sig = json.dumps(promos, sort_keys=True)
        if not force and sig == self.last_promo_sig:
            return
        self.last_promo_sig = sig

        carousel = self.ids.carousel_promo
        voucher_box = self.ids.voucher_container
        carousel.clear_widgets()
        voucher_box.clear_widgets()

        if not promos:
            kosong = Label(
                text='Belum ada promo aktif saat ini.',
                color=(0.9, 0.9, 0.95, 1),
                font_size='14sp',
            )
            carousel.add_widget(kosong)
            self.update_dots(0)
            return

        for promo in promos:
            carousel.add_widget(PromoBannerCard(promo))
            voucher_box.add_widget(VoucherCard(promo))

        self.update_dots(0)

    def update_dots(self, active_idx):
        dots = self.ids.dots_container
        dots.clear_widgets()
        total = len(self.ids.carousel_promo.slides)
        if total <= 1:
            return
        for i in range(total):
            is_active = (i == active_idx)
            dot = Label(
                size_hint=(None, None),
                size=(dp(22) if is_active else dp(8), dp(8)),
            )
            rgba = (1, 1, 1, 1) if is_active else (1, 1, 1, 0.40)
            _bind_bg(dot, rgba, radius=dp(4))
            dots.add_widget(dot)

    def slide_berikutnya(self, dt=None):
        if self.parent is None:
            self.hentikan_timer()
            return False
        carousel = self.ids.carousel_promo
        if len(carousel.slides) > 1:
            carousel.load_next()

    def geser_promo(self, arah):
        carousel = self.ids.carousel_promo
        if len(carousel.slides) <= 1:
            return
        if arah > 0:
            carousel.load_next()
        else:
            carousel.load_previous()
        # Reset jeda timer setelah user menggeser manual
        self.mulai_timer()


# ==========================================
# 4. TAB LAYANAN & TAB STATUS (USER)
# ==========================================
class LayananContentWidget(BoxLayout):
    pass


class StatusContentWidget(BoxLayout):
    def __init__(self, **kwargs):
        super(StatusContentWidget, self).__init__(**kwargs)
        self.last_sig = ''
        Clock.schedule_once(lambda dt: self.segarkan_data(force=True), 0)

    def cek_status_service(self):
        input_resi = self.ids.input_resi.text.strip().upper()
        label_hasil = self.ids.hasil_status

        if input_resi == '':
            label_hasil.text = 'Mohon ketik No. Pesanan / Service (Cth: ORD-001 atau ASUS)'
            label_hasil.color = (0.9, 0.2, 0.3, 1)
            return

        data = muat_data()

        # Cek di daftar pesanan asli terlebih dahulu
        for o in data['orders']:
            if o['order_code'].upper() == input_resi:
                label_hasil.text = (
                    f"{o['order_code']} - {o['layanan']}\n"
                    f"Status: {o['status']}\n"
                    f"Harga: {o['harga']} | Waktu: {o['waktu']}"
                )
                c = STATUS_COLORS.get(o['status'], [0.1, 0.5, 0.3, 1])
                label_hasil.color = tuple(c)
                return

        # Cek di database resi contoh
        database_resi = data.get('service_resi', {})
        if input_resi in database_resi:
            label_hasil.text = f'Nama Produk : {input_resi}\n{database_resi[input_resi]}'
            label_hasil.color = (0.1, 0.5, 0.3, 1)
        else:
            label_hasil.text = 'Nomor Service / Pesanan tidak ditemukan!'
            label_hasil.color = (0.9, 0.2, 0.3, 1)

    def segarkan_data(self, force=False):
        app = App.get_running_app()
        data = muat_data()
        my_orders = [o for o in data['orders'] if o['user'] == app.current_user]
        my_orders.sort(key=lambda x: x.get('id', 0), reverse=True)

        sig = json.dumps(my_orders, sort_keys=True)
        if not force and sig == self.last_sig:
            return
        self.last_sig = sig

        box = self.ids.orders_container
        box.clear_widgets()

        if not my_orders:
            box.add_widget(Label(
                text='Belum ada pesanan Anda.\nPesan layanan atau promo di tab Beranda!',
                color=(0.9, 0.92, 0.96, 1),
                font_size='13sp',
                halign='center',
                valign='middle',
                size_hint_y=None,
                height=dp(70),
            ))
            return

        for order in my_orders:
            box.add_widget(self._buat_kartu_pesanan_user(order))

    def _buat_kartu_pesanan_user(self, order):
        card = BoxLayout(
            orientation='vertical',
            padding=dp(12),
            spacing=dp(5),
            size_hint_y=None,
            height=dp(126),
        )
        _bind_bg(card, (1, 1, 1, 1), radius=dp(14))

        row_top = BoxLayout(size_hint_y=None, height=dp(24), spacing=dp(6))
        row_top.add_widget(Label(
            text=f"[b]{escape_markup(order['order_code'])}[/b]",
            markup=True,
            font_size='13sp',
            color=(0.15, 0.20, 0.30, 1),
            halign='left',
            valign='middle',
            text_size=(dp(120), None),
        ))
        status_text = order['status']
        badge = Label(
            text=f'[b]{escape_markup(status_text)}[/b]',
            markup=True,
            font_size='10sp',
            color=(1, 1, 1, 1),
            size_hint_x=None,
            width=dp(135),
            halign='center',
            valign='middle',
        )
        _bind_bg(badge, STATUS_COLORS.get(status_text, [0.4, 0.4, 0.5, 1]), radius=dp(8))
        row_top.add_widget(badge)
        card.add_widget(row_top)

        card.add_widget(Label(
            text=f"[b]{escape_markup(order['layanan'])}[/b]",
            markup=True,
            font_size='13sp',
            color=(0.18, 0.24, 0.34, 1),
            size_hint_y=None,
            height=dp(20),
            text_size=(dp(290), None),
            halign='left',
            valign='middle',
            shorten=True,
            shorten_from='right',
        ))

        card.add_widget(Label(
            text=f"{order['harga']}  |  Promo: {order['kode_promo']}  |  {order['waktu']}",
            font_size='11sp',
            color=(0.45, 0.48, 0.55, 1),
            size_hint_y=None,
            height=dp(18),
            text_size=(dp(290), None),
            halign='left',
            valign='middle',
        ))

        row_bot = BoxLayout(size_hint_y=None, height=dp(28), spacing=dp(8))
        row_bot.add_widget(Label(
            text=f"Bukti: {order['bukti_file']}",
            font_size='10sp',
            color=(0.35, 0.50, 0.65, 1),
            text_size=(dp(185), None),
            halign='left',
            valign='middle',
            shorten=True,
            shorten_from='right',
        ))
        btn_chat = Button(
            text='Tanya Admin',
            font_size='11sp',
            bold=True,
            size_hint_x=None,
            width=dp(96),
            background_normal='',
            background_color=(0, 0, 0, 0),
            color=(1, 1, 1, 1),
        )
        _bind_bg(btn_chat, (0.15, 0.55, 0.85, 1), radius=dp(8))
        btn_chat.bind(on_release=lambda inst: App.get_running_app().buka_chat_user())
        row_bot.add_widget(btn_chat)
        card.add_widget(row_bot)

        return card


# ==========================================
# 5. FITUR CHAT REUSABLE (USER & ADMIN)
# ==========================================
class ChatContentWidget(BoxLayout):
    partner_username = StringProperty('admin')
    viewer_role = StringProperty('user')
    header_title = StringProperty('Admin Service Laptop')
    header_subtitle = StringProperty('Online - Siap Membantu')
    avatar_char = StringProperty('A')
    show_back = BooleanProperty(False)

    def __init__(self, **kwargs):
        super(ChatContentWidget, self).__init__(**kwargs)
        self.last_sig = ''
        self.on_back_callback = None
        Clock.schedule_once(lambda dt: self._setup_quick_replies(), 0)
        Clock.schedule_once(lambda dt: self.segarkan_data(force=True), 0.05)

    def konfigurasi(self, partner_username, viewer_role, title, subtitle,
                    avatar_char, show_back=False, on_back=None):
        self.partner_username = partner_username
        self.viewer_role = viewer_role
        self.header_title = title
        self.header_subtitle = subtitle
        self.avatar_char = avatar_char[:1].upper() if avatar_char else '?'
        self.show_back = show_back
        self.on_back_callback = on_back
        self.last_sig = ''
        self._setup_quick_replies()
        self.segarkan_data(force=True)

    def _setup_quick_replies(self):
        box = self.ids.quick_reply_box
        box.clear_widgets()
        if self.viewer_role == 'admin':
            chips = ['Pesanan diterima!', 'Sedang dikerjakan', 'Siap diambil', 'Cek ulang bukti']
        else:
            chips = ['Cek pesanan saya', 'Sudah bayar', 'Estimasi selesai?', 'Lokasi toko?']

        for teks in chips:
            btn = Button(
                text=teks,
                font_size='11sp',
                bold=True,
                size_hint=(None, None),
                height=dp(28),
                width=dp(max(92, len(teks) * 6.8 + 20)),
                color=(0.12, 0.42, 0.72, 1),
                background_normal='',
                background_color=(0, 0, 0, 0),
            )
            _bind_bg(btn, (0.90, 0.95, 1, 1), radius=dp(12))
            btn.bind(on_release=lambda inst, t=teks: self.kirim_pesan(t))
            box.add_widget(btn)

    def _target_user_thread(self):
        app = App.get_running_app()
        return self.partner_username if self.viewer_role == 'admin' else app.current_user

    def segarkan_data(self, force=False):
        target_user = self._target_user_thread()
        if not target_user:
            return

        data = muat_data()
        thread = [m for m in data['messages'] if m['user'] == target_user]

        # Tandai pesan masuk sebagai sudah dibaca
        changed_read = False
        for m in data['messages']:
            if m['user'] == target_user:
                if self.viewer_role == 'user' and m['sender'] == 'admin' and not m.get('read_by_user', False):
                    m['read_by_user'] = True
                    changed_read = True
                elif self.viewer_role == 'admin' and m['sender'] == 'user' and not m.get('read_by_admin', False):
                    m['read_by_admin'] = True
                    changed_read = True
        if changed_read:
            simpan_data(data)

        sig = json.dumps(thread, sort_keys=True)
        if not force and sig == self.last_sig:
            return
        self.last_sig = sig

        box = self.ids.messages_box
        box.clear_widgets()

        if not thread:
            box.add_widget(Label(
                text='Belum ada pesan.\nMulai percakapan di bawah ini!',
                color=(0.45, 0.50, 0.58, 1),
                font_size='13sp',
                halign='center',
                valign='middle',
                size_hint_y=None,
                height=dp(90),
            ))
            return

        for msg in thread:
            box.add_widget(self._buat_bubble(msg))

        Clock.schedule_once(lambda dt: self._scroll_bawah(), 0.05)

    def _scroll_bawah(self):
        scroll = self.ids.chat_scroll
        if self.ids.messages_box.height > scroll.height:
            scroll.scroll_y = 0

    def _buat_bubble(self, msg):
        is_mine = (msg['sender'] == self.viewer_role)
        row = BoxLayout(
            orientation='horizontal',
            size_hint_y=None,
            padding=[dp(4), dp(2)],
        )

        max_text_w = dp(215)
        pad_x = dp(12)
        pad_y = dp(8)

        text_color = (1, 1, 1, 1) if is_mine else (0.14, 0.18, 0.24, 1)
        meta_color = (0.86, 0.94, 1, 1) if is_mine else (0.48, 0.52, 0.58, 1)
        bubble_bg = (0.12, 0.50, 0.84, 1) if is_mine else (1, 1, 1, 1)
        pengirim_label = 'Anda' if is_mine else ('Admin' if msg['sender'] == 'admin' else msg['user'])

        lbl_msg = Label(
            text=msg['text'],
            font_size='13sp',
            color=text_color,
            size_hint=(None, None),
            halign='left',
            valign='top',
            text_size=(None, None),
        )
        lbl_msg.texture_update()
        natural_w = lbl_msg.texture_size[0]
        if natural_w > max_text_w:
            lbl_msg.text_size = (max_text_w, None)
            lbl_msg.texture_update()
        msg_w = max(dp(36), min(max_text_w, lbl_msg.texture_size[0]))
        msg_h = max(dp(18), lbl_msg.texture_size[1])
        lbl_msg.size = (msg_w, msg_h)

        lbl_meta = Label(
            text=f"{pengirim_label}  {msg['time']}",
            font_size='10sp',
            color=meta_color,
            size_hint=(None, None),
            halign='right' if is_mine else 'left',
            valign='middle',
            text_size=(None, None),
        )
        lbl_meta.texture_update()
        meta_w = max(dp(60), lbl_meta.texture_size[0])
        meta_h = max(dp(14), lbl_meta.texture_size[1])

        content_w = min(max_text_w, max(msg_w, meta_w))
        lbl_meta.text_size = (content_w, None)
        lbl_meta.size = (content_w, meta_h)
        lbl_msg.text_size = (content_w, None)
        lbl_msg.texture_update()
        msg_h = max(dp(18), lbl_msg.texture_size[1])
        lbl_msg.size = (content_w, msg_h)

        bubble_w = content_w + pad_x * 2
        bubble_h = msg_h + meta_h + pad_y * 2 + dp(3)

        bubble = BoxLayout(
            orientation='vertical',
            size_hint=(None, None),
            size=(bubble_w, bubble_h),
            padding=[pad_x, pad_y, pad_x, pad_y],
            spacing=dp(3),
        )
        _bind_bg(bubble, bubble_bg, radius=dp(14))
        bubble.add_widget(lbl_msg)
        bubble.add_widget(lbl_meta)

        row.height = bubble_h + dp(4)
        if is_mine:
            row.add_widget(BoxLayout(size_hint_x=1))
            row.add_widget(bubble)
        else:
            row.add_widget(bubble)
            row.add_widget(BoxLayout(size_hint_x=1))
        return row

    def kirim_pesan(self, teks_cepat=None):
        teks = teks_cepat if teks_cepat is not None else self.ids.chat_input.text
        teks = teks.strip()
        if not teks:
            return
        target_user = self._target_user_thread()
        if not target_user:
            return

        tambah_pesan_db(target_user, self.viewer_role, teks)
        if teks_cepat is None:
            self.ids.chat_input.text = ''
        self.segarkan_data(force=True)

    def kembali(self):
        if self.on_back_callback:
            self.on_back_callback()


# ==========================================
# 6. TAB PROFILE & DASHBOARD USER
# ==========================================
class ProfileContentWidget(BoxLayout):
    def __init__(self, **kwargs):
        super(ProfileContentWidget, self).__init__(**kwargs)
        Clock.schedule_once(lambda dt: self.segarkan_data(), 0)

    def segarkan_data(self):
        app = App.get_running_app()
        data = muat_data()
        uname = app.current_user if app.current_user else 'user'
        jml_order = sum(1 for o in data['orders'] if o['user'] == uname)

        self.ids.prof_initial.text = uname[0].upper()
        if uname.lower() == 'sandi':
            self.ids.prof_name.text = 'Sandi Tri Pratama'
            self.ids.prof_sub1.text = 'NIM: 244855089'
            self.ids.prof_sub2.text = 'Teknik Informatika\nSTMIK Syaikh Zainuddin NW Anjani'
        else:
            self.ids.prof_name.text = uname
            self.ids.prof_sub1.text = 'Pelanggan Terdaftar'
            self.ids.prof_sub2.text = 'Member Aplikasi Service Laptop'
        self.ids.prof_order_count.text = f'Total Pesanan Anda: {jml_order}'

    def buka_chat(self):
        App.get_running_app().buka_chat_user()

    def logout(self):
        app = App.get_running_app()
        app.current_user = ''
        app.root.transition = SlideTransition(direction='right')
        app.root.current = 'login'


class DashboardScreen(Screen):
    tab_aktif = StringProperty('beranda')

    def __init__(self, **kwargs):
        super(DashboardScreen, self).__init__(**kwargs)
        self.active_widget = None
        self.poll_event = None
        self.pending_tab = None

    def on_enter(self):
        target = self.pending_tab if self.pending_tab else 'beranda'
        self.pending_tab = None
        self.ganti_tab(target)
        self._hentikan_poll()
        self.poll_event = Clock.schedule_interval(self._poll_update, 2.0)

    def on_leave(self):
        self._hentikan_poll()
        if isinstance(self.active_widget, BerandaContentWidget):
            self.active_widget.hentikan_timer()

    def _hentikan_poll(self):
        if self.poll_event is not None:
            self.poll_event.cancel()
            self.poll_event = None

    def _poll_update(self, dt):
        self._update_chat_badge()
        if self.active_widget is not None and hasattr(self.active_widget, 'segarkan_data'):
            self.active_widget.segarkan_data()

    def _update_chat_badge(self):
        app = App.get_running_app()
        data = muat_data()
        unread = hitung_unread_user(data, app.current_user)
        self.ids.nav_chat.text = f'Chat ({unread})' if unread > 0 else 'Chat'

    def ganti_tab(self, nama_tab):
        if isinstance(self.active_widget, BerandaContentWidget):
            self.active_widget.hentikan_timer()

        self.tab_aktif = nama_tab
        content_area = self.ids.content_area
        content_area.clear_widgets()

        if nama_tab == 'beranda':
            self.active_widget = BerandaContentWidget()
        elif nama_tab == 'layanan':
            self.active_widget = LayananContentWidget()
        elif nama_tab == 'status':
            self.active_widget = StatusContentWidget()
        elif nama_tab == 'chat':
            w = ChatContentWidget()
            w.konfigurasi(
                partner_username='admin',
                viewer_role='user',
                title='Admin Service Laptop',
                subtitle='Online - Siap Membantu',
                avatar_char='A',
                show_back=False,
            )
            self.active_widget = w
        elif nama_tab == 'profile':
            self.active_widget = ProfileContentWidget()

        content_area.add_widget(self.active_widget)
        self._update_chat_badge()


# ==========================================
# 7. PANEL ADMIN (PESANAN, CHAT, PROMO, PROFIL)
# ==========================================
class AdminOrdersWidget(BoxLayout):
    filter_aktif = StringProperty('Semua')

    def __init__(self, **kwargs):
        super(AdminOrdersWidget, self).__init__(**kwargs)
        self.last_sig = ''
        Clock.schedule_once(lambda dt: self.segarkan_data(force=True), 0)

    def pilih_filter(self, nama_filter):
        self.filter_aktif = nama_filter
        self.segarkan_data(force=True)

    def segarkan_data(self, force=False):
        data = muat_data()
        orders = list(data['orders'])
        orders.sort(key=lambda x: x.get('id', 0), reverse=True)

        total = len(orders)
        baru = sum(1 for o in orders if o['status'] == 'Menunggu Verifikasi')
        proses = sum(1 for o in orders if o['status'] == 'Proses Pengerjaan')
        selesai = sum(1 for o in orders if o['status'] == 'Selesai')

        self.ids.stat_total.text = str(total)
        self.ids.stat_baru.text = str(baru)
        self.ids.stat_proses.text = str(proses)
        self.ids.stat_selesai.text = str(selesai)

        if self.filter_aktif == 'Menunggu':
            tampil = [o for o in orders if o['status'] == 'Menunggu Verifikasi']
        elif self.filter_aktif == 'Proses':
            tampil = [o for o in orders if o['status'] == 'Proses Pengerjaan']
        elif self.filter_aktif == 'Selesai':
            tampil = [o for o in orders if o['status'] == 'Selesai']
        else:
            tampil = orders

        sig = self.filter_aktif + '|' + json.dumps(tampil, sort_keys=True)
        if not force and sig == self.last_sig:
            return
        self.last_sig = sig

        box = self.ids.admin_orders_box
        box.clear_widgets()

        if not tampil:
            box.add_widget(Label(
                text=f'Tidak ada pesanan pada filter "{self.filter_aktif}".',
                color=(0.45, 0.50, 0.58, 1),
                font_size='13sp',
                size_hint_y=None,
                height=dp(70),
            ))
            return

        for order in tampil:
            box.add_widget(self._buat_kartu_order_admin(order))

    def _buat_kartu_order_admin(self, order):
        has_note = order.get('catatan', '-') != '-'
        card = BoxLayout(
            orientation='vertical',
            padding=dp(12),
            spacing=dp(5),
            size_hint_y=None,
            height=dp(178) if has_note else dp(156),
        )
        _bind_bg(card, (1, 1, 1, 1), radius=dp(14))

        row1 = BoxLayout(size_hint_y=None, height=dp(24), spacing=dp(6))
        row1.add_widget(Label(
            text=f"[b]{escape_markup(order['order_code'])}[/b]  •  {escape_markup(order['user'])}",
            markup=True,
            font_size='13sp',
            color=(0.12, 0.16, 0.25, 1),
            text_size=(dp(160), None),
            halign='left',
            valign='middle',
            shorten=True,
            shorten_from='right',
        ))
        status_text = order['status']
        badge = Label(
            text=f'[b]{escape_markup(status_text)}[/b]',
            markup=True,
            font_size='10sp',
            color=(1, 1, 1, 1),
            size_hint_x=None,
            width=dp(125),
            halign='center',
            valign='middle',
        )
        _bind_bg(badge, STATUS_COLORS.get(status_text, [0.4, 0.4, 0.5, 1]), radius=dp(8))
        row1.add_widget(badge)
        card.add_widget(row1)

        card.add_widget(Label(
            text=f"[b]{escape_markup(order['layanan'])}[/b]",
            markup=True,
            font_size='13sp',
            color=(0.18, 0.24, 0.34, 1),
            size_hint_y=None,
            height=dp(20),
            text_size=(dp(295), None),
            halign='left',
            valign='middle',
            shorten=True,
            shorten_from='right',
        ))

        card.add_widget(Label(
            text=f"Harga: {order['harga']}  |  Promo: {order['kode_promo']}  |  {order['waktu']}",
            font_size='11sp',
            color=(0.42, 0.46, 0.54, 1),
            size_hint_y=None,
            height=dp(18),
            text_size=(dp(295), None),
            halign='left',
            valign='middle',
        ))

        card.add_widget(Label(
            text=f"Bukti: {order['bukti_file']}",
            font_size='11sp',
            color=(0.12, 0.48, 0.78, 1),
            size_hint_y=None,
            height=dp(18),
            text_size=(dp(295), None),
            halign='left',
            valign='middle',
            shorten=True,
            shorten_from='right',
        ))

        if has_note:
            card.add_widget(Label(
                text=f"Catatan: {order['catatan']}",
                font_size='11sp',
                color=(0.35, 0.35, 0.40, 1),
                size_hint_y=None,
                height=dp(18),
                text_size=(dp(295), None),
                halign='left',
                valign='middle',
                shorten=True,
                shorten_from='right',
            ))

        # Baris tombol aksi admin
        row_btn = BoxLayout(size_hint_y=None, height=dp(32), spacing=dp(6))
        oid = order['id']
        uname = order['user']

        actions = [
            ('Proses', (0.14, 0.50, 0.86, 1), 'Proses Pengerjaan'),
            ('Selesai', (0.09, 0.64, 0.38, 1), 'Selesai'),
            ('Tolak', (0.86, 0.20, 0.26, 1), 'Ditolak'),
        ]
        for label_btn, warna, target_status in actions:
            b = Button(
                text=label_btn,
                font_size='11sp',
                bold=True,
                color=(1, 1, 1, 1),
                background_normal='',
                background_color=(0, 0, 0, 0),
            )
            _bind_bg(b, warna, radius=dp(8))
            b.bind(on_release=lambda inst, _id=oid, _st=target_status: self.ubah_status(_id, _st))
            row_btn.add_widget(b)

        btn_chat = Button(
            text='Chat',
            font_size='11sp',
            bold=True,
            color=(1, 1, 1, 1),
            background_normal='',
            background_color=(0, 0, 0, 0),
        )
        _bind_bg(btn_chat, (0.38, 0.24, 0.72, 1), radius=dp(8))
        btn_chat.bind(on_release=lambda inst, _u=uname: App.get_running_app().buka_chat_admin(_u))
        row_btn.add_widget(btn_chat)

        card.add_widget(row_btn)
        return card

    def ubah_status(self, order_id, status_baru):
        data = muat_data()
        target_order = None
        for o in data['orders']:
            if o['id'] == order_id:
                o['status'] = status_baru
                target_order = o
                break
        if target_order is None:
            return

        # Otomatis kirim pesan update status ke chat user
        msgs = data['messages']
        next_msg_id = max([m.get('id', 0) for m in msgs], default=0) + 1
        msgs.append({
            'id': next_msg_id,
            'user': target_order['user'],
            'sender': 'admin',
            'text': (
                f"[UPDATE {target_order['order_code']}]\n"
                f"Status pesanan \"{target_order['layanan']}\" kini: {status_baru}."
            ),
            'time': waktu_sekarang(),
            'read_by_admin': True,
            'read_by_user': False,
        })
        simpan_data(data)
        self.segarkan_data(force=True)


class AdminChatListWidget(BoxLayout):
    def __init__(self, **kwargs):
        super(AdminChatListWidget, self).__init__(**kwargs)
        self.last_sig = ''
        Clock.schedule_once(lambda dt: self.segarkan_data(force=True), 0)

    def segarkan_data(self, force=False):
        data = muat_data()
        user_set = set(data['users'].keys())
        for m in data['messages']:
            user_set.add(m['user'])
        for o in data['orders']:
            user_set.add(o['user'])

        ringkasan_users = []
        for uname in user_set:
            thread = [m for m in data['messages'] if m['user'] == uname]
            unread = sum(1 for m in thread if m['sender'] == 'user' and not m.get('read_by_admin', False))
            last_msg = thread[-1] if thread else None
            last_id = last_msg['id'] if last_msg else 0
            preview = last_msg['text'].replace('\n', ' ') if last_msg else 'Belum ada pesan'
            waktu = last_msg['time'] if last_msg else '-'
            ringkasan_users.append({
                'user': uname,
                'unread': unread,
                'preview': preview,
                'time': waktu,
                'last_id': last_id,
            })

        ringkasan_users.sort(key=lambda x: (x['unread'] > 0, x['last_id']), reverse=True)
        sig = json.dumps(ringkasan_users, sort_keys=True)
        if not force and sig == self.last_sig:
            return
        self.last_sig = sig

        box = self.ids.admin_chat_list_box
        box.clear_widgets()

        if not ringkasan_users:
            box.add_widget(Label(
                text='Belum ada pelanggan terdaftar.',
                color=(0.45, 0.50, 0.58, 1),
                font_size='13sp',
                size_hint_y=None,
                height=dp(70),
            ))
            return

        for item in ringkasan_users:
            box.add_widget(self._buat_item_chat(item))

    def _buat_item_chat(self, item):
        btn_wrap = BoxLayout(
            orientation='horizontal',
            padding=dp(12),
            spacing=dp(12),
            size_hint_y=None,
            height=dp(72),
        )
        _bind_bg(btn_wrap, (1, 1, 1, 1), radius=dp(14))

        avatar = Label(
            text=item['user'][0].upper(),
            font_size='20sp',
            bold=True,
            color=(1, 1, 1, 1),
            size_hint=(None, None),
            size=(dp(44), dp(44)),
            pos_hint={'center_y': 0.5},
        )
        _bind_bg(avatar, (0.20, 0.44, 0.78, 1), radius=dp(22))
        btn_wrap.add_widget(avatar)

        mid = BoxLayout(orientation='vertical', spacing=dp(3))
        mid.add_widget(Label(
            text=f"[b]{escape_markup(item['user'])}[/b]",
            markup=True,
            font_size='14sp',
            color=(0.14, 0.18, 0.25, 1),
            text_size=(dp(170), None),
            halign='left',
            valign='bottom',
            shorten=True,
        ))
        mid.add_widget(Label(
            text=item['preview'],
            font_size='11sp',
            color=(0.45, 0.50, 0.58, 1),
            text_size=(dp(170), None),
            halign='left',
            valign='top',
            shorten=True,
            shorten_from='right',
        ))
        btn_wrap.add_widget(mid)

        right = BoxLayout(orientation='vertical', size_hint_x=None, width=dp(68), spacing=dp(4))
        right.add_widget(Label(
            text=item['time'],
            font_size='10sp',
            color=(0.50, 0.54, 0.60, 1),
            halign='right',
            valign='middle',
            text_size=(dp(68), None),
        ))
        if item['unread'] > 0:
            badge_wrap = BoxLayout(size_hint_y=None, height=dp(22))
            badge_wrap.add_widget(BoxLayout(size_hint_x=1))
            badge = Label(
                text=str(item['unread']),
                font_size='10sp',
                bold=True,
                color=(1, 1, 1, 1),
                size_hint=(None, None),
                size=(dp(22), dp(22)),
            )
            _bind_bg(badge, (0.90, 0.20, 0.26, 1), radius=dp(11))
            badge_wrap.add_widget(badge)
            right.add_widget(badge_wrap)
        else:
            right.add_widget(Label(text='', size_hint_y=None, height=dp(22)))
        btn_wrap.add_widget(right)

        # Jadikan seluruh area card bisa diklik dengan overlay transparan
        overlay = Button(
            text='',
            background_normal='',
            background_color=(0, 0, 0, 0),
        )
        overlay.bind(on_release=lambda inst, _u=item['user']: App.get_running_app().buka_chat_admin(_u))

        from kivy.uix.floatlayout import FloatLayout
        holder = FloatLayout(size_hint_y=None, height=dp(72))
        btn_wrap.size_hint = (1, 1)
        btn_wrap.pos_hint = {'x': 0, 'y': 0}
        overlay.size_hint = (1, 1)
        overlay.pos_hint = {'x': 0, 'y': 0}
        holder.add_widget(btn_wrap)
        holder.add_widget(overlay)
        return holder


class AdminPromoWidget(BoxLayout):
    tema_aktif = StringProperty('sunset')

    def __init__(self, **kwargs):
        super(AdminPromoWidget, self).__init__(**kwargs)
        self.last_sig = ''
        Clock.schedule_once(lambda dt: self.segarkan_data(force=True), 0)

    def pilih_tema(self, nama_tema):
        self.tema_aktif = nama_tema

    def tambah_promo(self):
        judul = self.ids.promo_judul.text.strip()
        subjudul = self.ids.promo_subjudul.text.strip()
        h_normal = self.ids.promo_harga_normal.text.strip()
        h_promo = self.ids.promo_harga_promo.text.strip()
        kode = self.ids.promo_kode.text.strip().upper()
        diskon = self.ids.promo_diskon.text.strip().upper()
        badge = self.ids.promo_badge.text.strip().upper()
        msg = self.ids.promo_status_msg

        if not judul or not subjudul or not kode:
            msg.text = 'Judul, Deskripsi, dan Kode wajib diisi!'
            msg.color = (0.90, 0.20, 0.26, 1)
            return

        data = muat_data()
        promos = data['promos']
        next_id = max([p.get('id', 0) for p in promos], default=0) + 1
        promos.insert(0, {
            'id': next_id,
            'badge': badge if badge else 'PROMO',
            'judul': judul,
            'subjudul': subjudul,
            'deskripsi': subjudul,
            'harga_normal': h_normal,
            'harga_promo': h_promo if h_promo else 'Cek Admin',
            'kode': kode,
            'diskon_tag': diskon if diskon else 'HEMAT',
            'masa_berlaku': 'Terbaru',
            'tema': self.tema_aktif,
        })
        simpan_data(data)

        for field_id in (
            'promo_judul', 'promo_subjudul', 'promo_harga_normal',
            'promo_harga_promo', 'promo_kode', 'promo_diskon', 'promo_badge',
        ):
            self.ids[field_id].text = ''

        msg.text = 'Promo baru dipublikasikan ke Beranda User!'
        msg.color = (0.09, 0.64, 0.38, 1)
        self.segarkan_data(force=True)

    def hapus_promo(self, promo_id):
        data = muat_data()
        data['promos'] = [p for p in data['promos'] if p['id'] != promo_id]
        simpan_data(data)
        self.segarkan_data(force=True)

    def segarkan_data(self, force=False):
        data = muat_data()
        promos = data['promos']
        sig = json.dumps(promos, sort_keys=True)
        if not force and sig == self.last_sig:
            return
        self.last_sig = sig

        box = self.ids.active_promo_list
        box.clear_widgets()

        if not promos:
            box.add_widget(Label(
                text='Belum ada promo aktif.',
                color=(0.45, 0.50, 0.58, 1),
                size_hint_y=None,
                height=dp(40),
            ))
            return

        for p in promos:
            tema = PROMO_THEMES.get(p.get('tema', 'sunset'), PROMO_THEMES['sunset'])
            row = BoxLayout(
                orientation='horizontal',
                padding=dp(10),
                spacing=dp(8),
                size_hint_y=None,
                height=dp(68),
            )
            _bind_bg(row, (1, 1, 1, 1), radius=dp(12))

            strip = Label(size_hint_x=None, width=dp(6))
            _bind_bg(strip, tema['bg'], radius=dp(3))
            row.add_widget(strip)

            info = BoxLayout(orientation='vertical', spacing=dp(2))
            info.add_widget(Label(
                text=f"[b]{escape_markup(p['judul'])}[/b]",
                markup=True,
                font_size='12sp',
                color=(0.14, 0.18, 0.25, 1),
                text_size=(dp(200), None),
                halign='left',
                valign='bottom',
                shorten=True,
            ))
            info.add_widget(Label(
                text=f"Kode: {p['kode']}  |  {p.get('harga_promo', '-')}",
                font_size='11sp',
                color=(0.45, 0.48, 0.55, 1),
                text_size=(dp(200), None),
                halign='left',
                valign='top',
            ))
            row.add_widget(info)

            btn_del = Button(
                text='Hapus',
                font_size='11sp',
                bold=True,
                size_hint_x=None,
                width=dp(62),
                size_hint_y=None,
                height=dp(32),
                pos_hint={'center_y': 0.5},
                color=(1, 1, 1, 1),
                background_normal='',
                background_color=(0, 0, 0, 0),
            )
            _bind_bg(btn_del, (0.86, 0.20, 0.26, 1), radius=dp(8))
            btn_del.bind(on_release=lambda inst, _pid=p['id']: self.hapus_promo(_pid))
            row.add_widget(btn_del)

            box.add_widget(row)


class AdminProfileWidget(BoxLayout):
    def __init__(self, **kwargs):
        super(AdminProfileWidget, self).__init__(**kwargs)
        Clock.schedule_once(lambda dt: self.segarkan_data(), 0)

    def segarkan_data(self):
        data = muat_data()
        self.ids.adm_stat_users.text = f"{len(data['users'])} Pelanggan"
        self.ids.adm_stat_orders.text = f"{len(data['orders'])} Pesanan"
        self.ids.adm_stat_promos.text = f"{len(data['promos'])} Promo Aktif"
        self.ids.adm_stat_unread.text = f"{hitung_total_unread_admin(data)} Pesan Baru"

    def logout(self):
        app = App.get_running_app()
        app.current_user = ''
        app.current_role = 'user'
        app.root.transition = SlideTransition(direction='right')
        app.root.current = 'login'


class AdminDashboardScreen(Screen):
    tab_aktif = StringProperty('orders')

    def __init__(self, **kwargs):
        super(AdminDashboardScreen, self).__init__(**kwargs)
        self.active_widget = None
        self.poll_event = None
        self.pending_tab = None

    def on_enter(self):
        target = self.pending_tab if self.pending_tab else self.tab_aktif
        self.pending_tab = None
        self.ganti_tab(target)
        self._hentikan_poll()
        self.poll_event = Clock.schedule_interval(self._poll_update, 2.0)

    def on_leave(self):
        self._hentikan_poll()

    def _hentikan_poll(self):
        if self.poll_event is not None:
            self.poll_event.cancel()
            self.poll_event = None

    def _poll_update(self, dt):
        self._update_badges()
        if self.active_widget is not None and hasattr(self.active_widget, 'segarkan_data'):
            self.active_widget.segarkan_data()

    def _update_badges(self):
        data = muat_data()
        baru = hitung_pesanan_baru(data)
        unread = hitung_total_unread_admin(data)
        self.ids.admin_badge_header.text = f'{baru} Baru' if baru > 0 else 'Aman'
        self.ids.admin_nav_orders.text = f'Pesanan ({baru})' if baru > 0 else 'Pesanan'
        self.ids.admin_nav_chat.text = f'Chat ({unread})' if unread > 0 else 'Chat'

    def refresh_sekarang(self):
        self._update_badges()
        if self.active_widget is not None and hasattr(self.active_widget, 'segarkan_data'):
            self.active_widget.segarkan_data(force=True)

    def ganti_tab(self, nama_tab):
        self.tab_aktif = nama_tab
        area = self.ids.admin_content_area
        area.clear_widgets()

        if nama_tab == 'orders':
            self.active_widget = AdminOrdersWidget()
        elif nama_tab == 'chat':
            self.active_widget = AdminChatListWidget()
        elif nama_tab == 'promo':
            self.active_widget = AdminPromoWidget()
        elif nama_tab == 'profile':
            self.active_widget = AdminProfileWidget()

        area.add_widget(self.active_widget)
        self._update_badges()


class AdminChatDetailScreen(Screen):
    target_user = StringProperty('')

    def __init__(self, **kwargs):
        super(AdminChatDetailScreen, self).__init__(**kwargs)
        self.chat_widget = None
        self.poll_event = None

    def on_enter(self):
        holder = self.ids.chat_widget_holder
        holder.clear_widgets()
        self.chat_widget = ChatContentWidget()
        self.chat_widget.konfigurasi(
            partner_username=self.target_user,
            viewer_role='admin',
            title=self.target_user,
            subtitle='Pelanggan Service Laptop',
            avatar_char=self.target_user[0] if self.target_user else 'U',
            show_back=True,
            on_back=self.kembali_ke_admin,
        )
        holder.add_widget(self.chat_widget)
        self._hentikan_poll()
        self.poll_event = Clock.schedule_interval(self._poll, 1.5)

    def on_leave(self):
        self._hentikan_poll()

    def _hentikan_poll(self):
        if self.poll_event is not None:
            self.poll_event.cancel()
            self.poll_event = None

    def _poll(self, dt):
        if self.chat_widget is not None:
            self.chat_widget.segarkan_data()

    def kembali_ke_admin(self):
        admin_scr = self.manager.get_screen('admin_dashboard')
        admin_scr.pending_tab = 'chat'
        self.manager.transition = SlideTransition(direction='right')
        self.manager.current = 'admin_dashboard'


# ==========================================
# 8. HALAMAN TERMS OF SERVICE & FEEDBACK
# ==========================================
class ToSScreen(Screen):
    def kirim_feedback(self):
        email_pengguna = self.ids.input_email_pengguna.text.strip()
        pesan_user = self.ids.input_feedback.text.strip()
        label_status = self.ids.status_feedback

        if email_pengguna == '' or pesan_user == '':
            label_status.text = 'Email dan Pesan tidak boleh kosong!'
            label_status.color = (0.9, 0.2, 0.3, 1)
            return

        if '@' not in email_pengguna or '.' not in email_pengguna:
            label_status.text = 'Format email tidak valid!'
            label_status.color = (0.9, 0.2, 0.3, 1)
            return

        label_status.text = 'Mengirim pesan ke Google Admin...'
        label_status.color = (0.9, 0.5, 0.1, 1)

        body = (
            f'Admin,\n\nAnda menerima masukan baru dari pengguna.\n\n'
            f'Email Pengguna: {email_pengguna}\n'
            f'Pesan Pengguna:\n"{pesan_user}"\n\n'
            f'- Dikirim secara otomatis dari Aplikasi Kivy.'
        )
        kirim_email_smtp_async(
            subject='Aplikasi Service Laptop - Feedback & Saran Baru!',
            body=body,
            on_success=self.update_ui_success,
            on_error=self.update_ui_simulasi,
        )

    def update_ui_success(self):
        self.ids.input_email_pengguna.text = ''
        self.ids.input_feedback.text = ''
        self.ids.status_feedback.text = 'Kesan & Pesan berhasil dikirim ke Google Admin!'
        self.ids.status_feedback.color = (0.1, 0.7, 0.4, 1)

    def update_ui_simulasi(self, err=''):
        if 'SMTP_APP_PASSWORD' in err:
            self.ids.status_feedback.text = 'Set env SMTP_APP_PASSWORD untuk kirim email aktif.'
        else:
            self.ids.status_feedback.text = 'BETA MOD: Gagal terhubung ke SMTP, periksa koneksi.'
        self.ids.status_feedback.color = (0.9, 0.2, 0.3, 1)


# ==========================================
# 9. APLIKASI UTAMA
# ==========================================
class SandiApp(App):
    current_user = StringProperty('')
    current_role = StringProperty('user')

    def build(self):
        # KV dan aset dicari dari folder main.py, bukan working directory terminal/IDE.
        os.chdir(APP_DIR)
        Builder.load_file(os.path.join(APP_DIR, 'login.kv'))

        sm = ScreenManager()
        sm.add_widget(LoginScreen(name='login'))
        sm.add_widget(RegisterScreen(name='register'))
        sm.add_widget(DashboardScreen(name='dashboard'))
        sm.add_widget(AdminDashboardScreen(name='admin_dashboard'))
        sm.add_widget(AdminChatDetailScreen(name='admin_chat_detail'))
        sm.add_widget(ToSScreen(name='tos'))
        return sm

    def buka_chat_user(self):
        dash = self.root.get_screen('dashboard')
        if self.root.current == 'dashboard':
            dash.ganti_tab('chat')
        else:
            dash.pending_tab = 'chat'
            self.root.transition = SlideTransition(direction='left')
            self.root.current = 'dashboard'

    def buka_chat_admin(self, target_user):
        detail = self.root.get_screen('admin_chat_detail')
        detail.target_user = target_user
        self.root.transition = SlideTransition(direction='left')
        self.root.current = 'admin_chat_detail'

    def tampilkan_popup(self, judul, deskripsi, harga='', kode_promo=''):
        state = {
            'catatan': '',
            'bukti_file': '',
        }

        konten = BoxLayout(orientation='vertical', padding=dp(14), spacing=dp(10))
        area_info = BoxLayout(orientation='vertical', size_hint_y=1, spacing=dp(8))

        scroll_desc = ScrollView(size_hint_y=0.65)
        teks_deskripsi = Label(
            text=deskripsi,
            text_size=(dp(260), None),
            size_hint_y=None,
            halign='center',
            valign='middle',
            color=(0.2, 0.2, 0.25, 1),
            font_size='13sp',
        )
        teks_deskripsi.bind(texture_size=lambda inst, val: setattr(inst, 'height', max(dp(70), val[1])))
        scroll_desc.add_widget(teks_deskripsi)
        area_info.add_widget(scroll_desc)

        if kode_promo:
            chip = Label(
                text=f'[b]KODE PROMO: {escape_markup(kode_promo)}[/b]',
                markup=True,
                font_size='11sp',
                color=(0.08, 0.45, 0.30, 1),
                size_hint_y=None,
                height=dp(26),
            )
            _bind_bg(chip, (0.86, 0.98, 0.92, 1), radius=dp(8))
            area_info.add_widget(chip)

        input_catatan = TextInput(
            hint_text='Catatan / Tipe laptop (opsional)...',
            multiline=False,
            size_hint_y=None,
            height=dp(40),
            font_size='12sp',
            padding=[dp(10), dp(10), dp(10), dp(10)],
        )
        area_info.add_widget(input_catatan)
        konten.add_widget(area_info)

        box_tombol = BoxLayout(orientation='horizontal', spacing=dp(8), size_hint_y=None, height=dp(42))

        tombol_bayar = Button(
            text='Bayar',
            background_normal='',
            background_color=(0.1, 0.7, 0.4, 1),
            bold=True,
            font_size='12sp',
        )
        tombol_tanya = Button(
            text='Chat Admin',
            background_normal='',
            background_color=(0.15, 0.55, 0.85, 1),
            bold=True,
            font_size='12sp',
        )
        tombol_tutup = Button(
            text='Batal',
            background_normal='',
            background_color=(0.9, 0.2, 0.3, 1),
            bold=True,
            font_size='12sp',
        )

        box_tombol.add_widget(tombol_bayar)
        box_tombol.add_widget(tombol_tanya)
        box_tombol.add_widget(tombol_tutup)
        konten.add_widget(box_tombol)

        popup = Popup(
            title=judul,
            title_color=(0.15, 0.18, 0.25, 1),
            content=konten,
            size_hint=(None, None),
            size=(dp(326), dp(390)),
            auto_dismiss=True,
            title_align='center',
            background='',
            background_color=(1, 1, 1, 1),
            separator_color=(0.15, 0.55, 0.85, 1),
        )

        def buka_chat_langsung(instance):
            popup.dismiss()
            self.buka_chat_user()

        def buka_status_langsung(instance):
            popup.dismiss()
            dash = self.root.get_screen('dashboard')
            dash.ganti_tab('status')

        def proses_selesai(instance):
            uname = self.current_user if self.current_user else 'guest'
            order = buat_pesanan_baru(
                username=uname,
                layanan=judul,
                harga=harga,
                kode_promo=kode_promo,
                catatan=state['catatan'],
                bukti_file=state['bukti_file'] or 'struk_transfer.jpeg',
            )

            # Kirim juga notifikasi email ke admin secara async (jika SMTP aktif)
            body = (
                f"Pesanan baru masuk!\n\n"
                f"Order ID: {order['order_code']}\n"
                f"User: {order['user']}\n"
                f"Layanan: {order['layanan']}\n"
                f"Harga: {order['harga']}\n"
                f"Promo: {order['kode_promo']}\n"
                f"Catatan: {order['catatan']}\n"
                f"Bukti: {order['bukti_file']}\n"
                f"Waktu: {order['waktu']}"
            )
            kirim_email_smtp_async(
                subject=f"Pesanan Baru {order['order_code']} - {order['layanan']}",
                body=body,
            )

            area_info.clear_widgets()
            teks_sukses = Label(
                text=(
                    f"[b]Pesanan Terkirim ke Admin![/b]\n\n"
                    f"No. Pesanan: [color=#1A73E8][b]{order['order_code']}[/b][/color]\n"
                    f"Layanan: {judul}\n"
                    f"Status: Menunggu Verifikasi\n\n"
                    f"Notifikasi juga sudah dikirim ke ruang Chat Admin."
                ),
                markup=True,
                halign='center',
                valign='middle',
                text_size=(dp(270), None),
                color=(0.10, 0.45, 0.28, 1),
                font_size='13sp',
            )
            area_info.add_widget(teks_sukses)

            box_tombol.clear_widgets()
            btn_cek = Button(
                text='Cek Status',
                background_normal='',
                background_color=(0.1, 0.7, 0.4, 1),
                bold=True,
                font_size='12sp',
            )
            btn_cek.bind(on_release=buka_status_langsung)

            btn_chat = Button(
                text='Chat Admin',
                background_normal='',
                background_color=(0.15, 0.55, 0.85, 1),
                bold=True,
                font_size='12sp',
            )
            btn_chat.bind(on_release=buka_chat_langsung)

            btn_ok = Button(
                text='Tutup',
                background_normal='',
                background_color=(0.45, 0.50, 0.58, 1),
                bold=True,
                font_size='12sp',
            )
            btn_ok.bind(on_release=popup.dismiss)

            box_tombol.add_widget(btn_cek)
            box_tombol.add_widget(btn_chat)
            box_tombol.add_widget(btn_ok)

        def simulasi_pilih_file(instance):
            uname = self.current_user if self.current_user else 'user'
            nama_file = f'struk_{uname}_{datetime.now().strftime("%H%M%S")}.jpeg'
            state['bukti_file'] = nama_file
            instance.text = nama_file
            instance.background_color = (0.15, 0.55, 0.85, 1)
            tombol_bayar.disabled = False
            tombol_bayar.unbind(on_release=tampilkan_upload)
            tombol_bayar.bind(on_release=proses_selesai)

        def tampilkan_upload(instance):
            area_info.clear_widgets()
            instruksi_upload = Label(
                text='Silakan upload bukti transfer Anda\n(otomatis terkirim ke Panel Admin)',
                halign='center',
                valign='middle',
                color=(0.2, 0.2, 0.25, 1),
                bold=True,
                font_size='13sp',
                size_hint_y=0.45,
            )
            tombol_pilih = Button(
                text='+ Pilih Foto/File Bukti',
                size_hint_y=0.35,
                background_normal='',
                background_color=(0.55, 0.58, 0.64, 1),
                bold=True,
                font_size='12sp',
            )
            tombol_pilih.bind(on_release=simulasi_pilih_file)
            area_info.add_widget(instruksi_upload)
            area_info.add_widget(tombol_pilih)

            box_tombol.clear_widgets()
            tombol_bayar.text = 'Kirim Pesanan'
            tombol_bayar.disabled = True
            tombol_bayar.unbind(on_release=tampilkan_upload)
            box_tombol.add_widget(tombol_bayar)
            box_tombol.add_widget(tombol_tutup)

        def tampilkan_qr(instance):
            state['catatan'] = input_catatan.text.strip()
            area_info.clear_widgets()
            gambar_qr = Image(
                source='qr_code.jpeg',
                size_hint_y=0.80,
                allow_stretch=True,
            )
            label_harga = f'Total: {harga}  |  ' if harga else ''
            instruksi_qr = Label(
                text=f'{label_harga}Scan QR & simpan bukti bayar',
                color=(0.2, 0.2, 0.25, 1),
                bold=True,
                font_size='12sp',
                size_hint_y=0.20,
            )
            area_info.add_widget(gambar_qr)
            area_info.add_widget(instruksi_qr)

            box_tombol.clear_widgets()
            tombol_bayar.text = 'Sudah Bayar'
            tombol_bayar.unbind(on_release=tampilkan_qr)
            tombol_bayar.bind(on_release=tampilkan_upload)
            box_tombol.add_widget(tombol_bayar)
            box_tombol.add_widget(tombol_tutup)

        tombol_bayar.bind(on_release=tampilkan_qr)
        tombol_tanya.bind(on_release=buka_chat_langsung)
        tombol_tutup.bind(on_release=popup.dismiss)

        popup.open()


if __name__ == '__main__':
    SandiApp().run()