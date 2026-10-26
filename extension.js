import { Extension } from 'resource:///org/gnome/shell/extensions/extension.js';
import * as PanelMenu from 'resource:///org/gnome/shell/ui/panelMenu.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import Clutter from 'gi://Clutter';
import St from 'gi://St';
import GLib from 'gi://GLib';
import Gio from 'gi://Gio';

export default class FocusTimeExtension extends Extension {
    enable() {
        // Inisialisasi State Default (Detik)
        this._focusDuration = 25 * 60; 
        this._breakDuration = 5 * 60;  
        this._timeLeft = this._focusDuration;
        this._timerId = null;
        this._isBreak = false; 

        // Buat Tombol Utama di Top Bar sebelah kiri
        this._indicator = new PanelMenu.Button(0.5, this.metadata.name, false);
        this._label = new St.Label({
            text: '🎯 Focus: Ready',
            y_align: Clutter.ActorAlign.CENTER
        });
        this._indicator.add_child(this._label);

        // MENU: Tombol Start/Pause Dinamis
        this._itemStart = new PopupMenu.PopupMenuItem('🚀 Start Focus');
        this._itemStart.connect('activate', () => this._startTimer());
        this._indicator.menu.addMenuItem(this._itemStart);

        // MENU: Tombol Reset
        this._itemStop = new PopupMenu.PopupMenuItem('🛑 Reset');
        this._itemStop.connect('activate', () => this._resetTimer());
        this._indicator.menu.addMenuItem(this._itemStop);

        this._indicator.menu.addMenuItem(new PopupMenu.PopupSeparatorMenuItem());

        // SUBMENU: Custom Durasi Fokus
        let focusSubMenu = new PopupMenu.PopupSubMenuMenuItem('⏱️ Set Focus Duration');
        const focusOptions = [ 15, 25, 45, 60];
        focusOptions.forEach(mins => {
            let item = new PopupMenu.PopupMenuItem(`${mins} Minutes`);
            item.connect('activate', () => {
                this._focusDuration = mins * 60;
                if (!this._timerId && !this._isBreak) {
                    this._timeLeft = this._focusDuration;
                    this._updateDisplay();
                }
            });
            focusSubMenu.menu.addMenuItem(item);
        });
        this._indicator.menu.addMenuItem(focusSubMenu);

        // SUBMENU: Custom Durasi Istirahat
        let breakSubMenu = new PopupMenu.PopupSubMenuMenuItem('☕ Set Break Duration');
        const breakOptions = [5, 10, 15];
        breakOptions.forEach(mins => {
            let item = new PopupMenu.PopupMenuItem(`${mins} Minutes`);
            item.connect('activate', () => {
                this._breakDuration = mins * 60;
                if (!this._timerId && this._isBreak) {
                    this._timeLeft = this._breakDuration;
                    this._updateDisplay();
                }
            });
            breakSubMenu.menu.addMenuItem(item);
        });
        this._indicator.menu.addMenuItem(breakSubMenu);

        // Daftarkan ke Panel SEBELAH KIRI
        Main.panel.addToStatusArea(this.uuid, this._indicator, 1, 'left');
        this._updateDisplay();
    }

    // --- LOGIKA UTAMA TIMER ---

    _startTimer() {
        if (this._timerId) return; 

        this._itemStart.setSensitive(false); 

        this._timerId = GLib.timeout_add_seconds(GLib.PRIORITY_DEFAULT, 1, () => {
            if (this._timeLeft > 0) {
                this._timeLeft--;
                this._updateDisplay();
                return GLib.SOURCE_CONTINUE; 
            } else {
                this._timerFinished();
                return GLib.SOURCE_REMOVE; 
            }
        });
    }

    _timerFinished() {
        this._timerId = null;
        this._itemStart.setSensitive(true); 

        let title, body, soundEvent, iconName;

        if (!this._isBreak) {
            this._isBreak = true;
            this._timeLeft = this._breakDuration;
            title = "Waktu Fokus Selesai!";
            body = "Kerja bagus, Ari! Waktunya istirahat. Klik tombol di top bar untuk memulai jeda. ☕";
            this._itemStart.label.set_text('☕ Start Break');
            soundEvent = "complete"; 
            iconName = "weather-clear-night-symbolic";
        } else {
            this._isBreak = false;
            this._timeLeft = this._focusDuration;
            title = "Waktu Istirahat Selesai!";
            body = "Waktu istirahat habis. Yuk klik start lagi di top bar buat kembali produktif! 🚀";
            this._itemStart.label.set_text('🚀 Start Focus');
            soundEvent = "alarm-clock-elapsed"; 
            iconName = "alarm-symbolic";
        }

        // 🔥 TRICK UTAMA: Pemicu Notifikasi via CLI Subprocess (100% Async & Terisolasi)
        try {
            Gio.Subprocess.new(
                ['Focus Time!', '-i', iconName, title, body],
                Gio.SubprocessFlags.NONE
            );
        } catch (e) {
            console.error(`Gagal mengirim notifikasi via CLI: ${e.message}`);
        }

        // Pemicu Suara via CLI Subprocess
        try {
            Gio.Subprocess.new(
                ['canberra-gtk-play', '-i', soundEvent],
                Gio.SubprocessFlags.NONE
            );
        } catch (e) {
            console.error(`Gagal memutar suara via CLI: ${e.message}`);
        }

        this._updateDisplay();
    }

    _resetTimer() {
        if (this._timerId) {
            GLib.Source.remove(this._timerId);
            this._timerId = null;
        }
        this._isBreak = false;
        this._timeLeft = this._focusDuration;
        this._itemStart.setSensitive(true);
        this._itemStart.label.set_text('🚀 Start Focus');
        this._updateDisplay();
    }

    _updateDisplay() {
        let mins = Math.floor(this._timeLeft / 60);
        let secs = this._timeLeft % 60;
        let timeString = `${mins.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}`;

        if (this._timerId) {
            let icon = this._isBreak ? '☕' : '⏳';
            this._label.set_text(`${icon} ${timeString}`);
        } else {
            let stateName = this._isBreak ? 'Ready to Break' : 'Ready to Focus';
            this._label.set_text(`🎯 ${stateName} (${mins}m)`);
        }
    }

    disable() {
        if (this._timerId) {
            GLib.Source.remove(this._timerId);
            this._timerId = null;
        }
        if (this._indicator) {
            this._indicator.destroy();
            this._indicator = null;
        }
        this._label = null;
        this._itemStart = null;
        this._itemStop = null;
    }
}
