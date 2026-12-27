const tg = window.Telegram.WebApp;
tg.expand(); tg.setHeaderColor('#0b0f19'); tg.setBackgroundColor('#0b0f19');
const initData = tg.initData;
const headers = { 'X-Telegram-Init-Data': initData };
let cChart, wChart;

// ===== FITUR DRAG & SCROLL UNTUK LAPTOP =====
document.querySelectorAll('.sub-tabs').forEach(slider => {
    let isDown = false;
    let startX;
    let scrollLeft;

    slider.addEventListener('mousedown', (e) => {
        isDown = true;
        slider.classList.add('active');
        startX = e.pageX - slider.offsetLeft;
        scrollLeft = slider.scrollLeft;
    });
    slider.addEventListener('mouseleave', () => {
        isDown = false;
        slider.classList.remove('active');
    });
    slider.addEventListener('mouseup', () => {
        isDown = false;
        slider.classList.remove('active');
    });
    slider.addEventListener('mousemove', (e) => {
        if (!isDown) return;
        e.preventDefault();
        const x = e.pageX - slider.offsetLeft;
        const walk = (x - startX) * 2;
        slider.scrollLeft = scrollLeft - walk;
    });
    slider.addEventListener('wheel', (e) => {
        if (e.deltaY !== 0) {
            e.preventDefault();
            slider.scrollLeft += e.deltaY;
        }
    }, { passive: false });
});

function switchTab(tabName, btn) {
    document.querySelectorAll('.page').forEach(p => p.classList.remove('active'));
    document.querySelectorAll('.nav-btn').forEach(b => b.classList.remove('active'));
    document.getElementById('page-' + tabName).classList.add('active');
    if(btn && btn.classList.contains('nav-btn')) btn.classList.add('active');
    
    const wrapper = document.getElementById('chatInputWrapper');
    wrapper.style.display = (tabName === 'chat') ? 'flex' : 'none';
    
    const header = document.getElementById('globalHeader');
    header.style.display = (tabName === 'profile' || tabName === 'help') ? 'none' : 'flex';
    document.getElementById('app-container').style.paddingTop = (tabName === 'profile' || tabName === 'help') ? '20px' : '75px';

    if (tabName === 'history') loadHistory();
    if (tabName === 'dashboard') refreshData(); 
    if (tabName === 'gym') loadStats();
    if (tabName === 'profile') loadProfile();
    if (tabName === 'chat') loadChatHistory();
}

function switchSubTab(parent, sub, btn) {
    document.querySelectorAll(`#page-${parent} .sub-tab-btn`).forEach(b => b.classList.remove('active'));
    btn.classList.add('active');

    if(parent === 'nutrisi') {
        document.getElementById('sub-nutrisi-food').style.display = (sub === 'food') ? 'block' : 'none';
        document.getElementById('sub-nutrisi-water').style.display = (sub === 'water') ? 'block' : 'none';
        document.getElementById('sub-nutrisi-meal').style.display = (sub === 'meal') ? 'block' : 'none';
    } else if (parent === 'gym') {
        document.getElementById('sub-gym-stats').style.display = (sub === 'stats') ? 'block' : 'none';
        document.getElementById('sub-gym-program').style.display = (sub === 'program') ? 'block' : 'none';
        document.getElementById('sub-gym-log').style.display = (sub === 'log') ? 'block' : 'none';
        document.getElementById('sub-gym-scan').style.display = (sub === 'scan') ? 'block' : 'none';
    }
}

function renderSubscriptionCard(sub) {
    const card = document.getElementById('dashSubCard');
    const titleEl = document.getElementById('dashSubTitle');
    const remEl = document.getElementById('dashSubRemaining');
    const untilEl = document.getElementById('dashSubUntil');
    const iconEl = document.getElementById('dashSubIcon');
    if (!card || !sub) return;

    if (sub.is_admin) {
        card.style.background = 'rgba(245, 158, 11, 0.12)';
        card.style.borderColor = 'rgba(245, 158, 11, 0.35)';
        titleEl.style.color = '#f59e0b';
        titleEl.innerText = '👑 Paket Admin';
        remEl.innerText = 'Unlimited';
        untilEl.innerText = 'Akses penuh tanpa batas waktu';
        iconEl.innerText = '👑';
        return;
    }

    if (!sub.is_active) {
        card.style.background = 'rgba(239, 68, 68, 0.15)';
        card.style.borderColor = 'rgba(239, 68, 68, 0.45)';
        titleEl.style.color = '#ef4444';
        titleEl.innerText = `🔒 ${sub.package_label || 'Masa Aktif'}`;
        remEl.innerText = 'Sudah habis';
        untilEl.innerText = 'Ketik /start di bot untuk perpanjang VIP';
        iconEl.innerText = '🔒';
        return;
    }

    const isTrial = sub.package_type === 'trial';
    if (sub.is_expiring_soon) {
        card.style.background = 'rgba(239, 68, 68, 0.15)';
        card.style.borderColor = 'rgba(239, 68, 68, 0.45)';
        titleEl.style.color = '#f87171';
        titleEl.innerText = `⚠️ ${sub.package_label} Hampir Habis`;
        remEl.innerText = sub.remaining_text || '-';
        untilEl.innerText = `Berakhir: ${sub.premium_until_wib || '-'} • Perpanjang di /start`;
        iconEl.innerText = '⏰';
    } else if (isTrial) {
        card.style.background = 'rgba(139, 92, 246, 0.14)';
        card.style.borderColor = 'rgba(139, 92, 246, 0.38)';
        titleEl.style.color = '#a78bfa';
        titleEl.innerText = `🧪 Masa Aktif (${sub.package_label})`;
        remEl.innerText = sub.remaining_text || '-';
        untilEl.innerText = `Berakhir: ${sub.premium_until_wib || '-'}`;
        iconEl.innerText = '⏳';
    } else {
        card.style.background = 'rgba(245, 158, 11, 0.12)';
        card.style.borderColor = 'rgba(245, 158, 11, 0.35)';
        titleEl.style.color = '#f59e0b';
        titleEl.innerText = `👑 Masa Aktif (${sub.package_label})`;
        remEl.innerText = sub.remaining_text || '-';
        untilEl.innerText = `Berakhir: ${sub.premium_until_wib || '-'}`;
        iconEl.innerText = '👑';
    }
}

async function refreshData() {
    try {
        const res = await fetch('/api/chart_data', { headers });
        if (!res.ok) {
            const errText = await res.text();
            alert("GAGAL API CHART! Status: " + res.status + "\nPesan: " + errText);
            return;
        }
        const data = await res.json();

        if (data.subscription) {
            renderSubscriptionCard(data.subscription);
        }
        
        if(data.daily && data.daily.length > 0) {
            const today = data.daily[data.daily.length - 1];
            document.getElementById('dashWaterVal').innerText = today.total_air || 0;
            document.getElementById('dashMasuk').innerText = today.total_kalori_masuk || 0;
            document.getElementById('dashBakar').innerText = today.total_kalori_keluar || 0;
            
            let target = 2500;
            document.getElementById('dashBatas').innerText = target;
            document.getElementById('dashSisa').innerText = target - (today.total_kalori_masuk - today.total_kalori_keluar);
        }
        
        if (data.streak !== undefined) {
            document.getElementById('dashStreak').innerText = data.streak;
        }
        
        renderCharts(data);
    } catch (err) { 
        alert("Error Chart: " + err.message);
    }
}

function formatTanggal(dateStr) {
    const d = new Date(dateStr);
    const months = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Ags", "Sep", "Okt", "Nov", "Des"];
    return `${d.getDate()} ${months[d.getMonth()]}`;
}

function renderCharts(data) {
    if (cChart) cChart.destroy(); 
    if (wChart) wChart.destroy();

    Chart.defaults.color = '#94a3b8'; 
    Chart.defaults.font.family = "'Inter', sans-serif";
    Chart.defaults.font.size = 11;

    const ctxCal = document.getElementById('calorieChart').getContext('2d');
    
    let gradientBlue = ctxCal.createLinearGradient(0, 0, 0, 200);
    gradientBlue.addColorStop(0, 'rgba(59, 130, 246, 1)');
    gradientBlue.addColorStop(1, 'rgba(59, 130, 246, 0.2)');

    let gradientRed = ctxCal.createLinearGradient(0, 0, 0, 200);
    gradientRed.addColorStop(0, 'rgba(239, 68, 68, 1)');
    gradientRed.addColorStop(1, 'rgba(239, 68, 68, 0.2)');

    let labelsCal = data.daily.map(i => formatTanggal(i.tanggal));
    let dataMasuk = data.daily.map(i => i.total_kalori_masuk);
    let dataBakar = data.daily.map(i => i.total_kalori_keluar);
    
    if (labelsCal.length === 1) {
        labelsCal = [formatTanggal(new Date(Date.now() - 86400000).toISOString().split('T')[0]), labelsCal[0]];
        dataMasuk = [0, dataMasuk[0]];
        dataBakar = [0, dataBakar[0]];
    }

    cChart = new Chart(ctxCal, {
        type: 'bar', 
        data: { 
            labels: labelsCal, 
            datasets: [
                { label: 'Masuk', data: dataMasuk, backgroundColor: gradientBlue, borderRadius: 6, barPercentage: 0.6, categoryPercentage: 0.8 }, 
                { label: 'Bakar', data: dataBakar, backgroundColor: gradientRed, borderRadius: 6, barPercentage: 0.6, categoryPercentage: 0.8 }
            ] 
        },
        options: { 
            responsive: true, maintainAspectRatio: false,
            plugins: { 
                legend: { position: 'top', labels: { boxWidth: 12, usePointStyle: true, pointStyle: 'circle' } },
                tooltip: { backgroundColor: 'rgba(15, 23, 42, 0.9)', titleFont: { size: 13 }, bodyFont: { size: 13 }, padding: 10, cornerRadius: 8 }
            }, 
            scales: { 
                x: { grid: { display: false } }, 
                y: { beginAtZero: true, suggestedMax: 2000, grid: { color: 'rgba(255,255,255,0.05)' }, border: { display: false } } 
            } 
        }
    });

    const ctxWeight = document.getElementById('weightChart').getContext('2d');
    
    let gradientGreen = ctxWeight.createLinearGradient(0, 0, 0, 200);
    gradientGreen.addColorStop(0, 'rgba(16, 185, 129, 0.4)'); 
    gradientGreen.addColorStop(1, 'rgba(16, 185, 129, 0)');

    let labelsWeight = data.weight.map(i => formatTanggal(i.tanggal));
    let dataWeight = data.weight.map(i => i.berat);
    
    if (labelsWeight.length === 1) {
        labelsWeight = [formatTanggal(new Date(Date.now() - 86400000).toISOString().split('T')[0]), labelsWeight[0]];
        dataWeight = [dataWeight[0], dataWeight[0]];
    }

    wChart = new Chart(ctxWeight, {
        type: 'line', 
        data: { 
            labels: labelsWeight, 
            datasets: [{ 
                label: 'Berat (kg)', data: dataWeight, borderColor: '#10b981', borderWidth: 3,
                backgroundColor: gradientGreen, fill: true, tension: 0.4,
                pointBackgroundColor: '#10b981', pointBorderColor: '#0b0f19', pointBorderWidth: 2,
                pointRadius: 5, pointHoverRadius: 7
            }] 
        },
        options: { 
            responsive: true, maintainAspectRatio: false,
            plugins: { 
                legend: { display: false },
                tooltip: { backgroundColor: 'rgba(15, 23, 42, 0.9)', titleFont: { size: 13 }, bodyFont: { size: 13 }, padding: 10, cornerRadius: 8,
                    callbacks: { label: function(context) { return context.parsed.y + ' kg'; } } }
            }, 
            scales: { 
                x: { grid: { display: false } }, 
                y: { beginAtZero: false, grid: { color: 'rgba(255,255,255,0.05)' }, border: { display: false },
                    ticks: { callback: function(value) { return value + ' kg'; } } } 
            } 
        }
    });
}

async function loadStats() {
    const res = await fetch('/api/get_stats', { headers });
    const data = await res.json();
    document.getElementById('statMakan').innerText = data.stats.makanan || 0;
    document.getElementById('statAir').innerText = data.stats.air || 0;
    document.getElementById('statGym').innerText = data.stats.gym || 0;
}

async function loadProfile() {
    try {
        const res = await fetch('/api/profile', { headers });
        
        if (!res.ok) {
            const errText = await res.text();
            alert("GAGAL API PROFILE! Status: " + res.status + "\nPesan: " + errText);
            return;
        }
        
        const data = await res.json();
        document.getElementById('headerName').innerText = data.nama || "Admin";
        document.getElementById('headerBmi').innerText = `BMI: ${data.bmi || 0}`;
        document.getElementById('headerStats').innerText = `${data.tinggi || 0} cm | ${data.berat || 0} kg`;
        document.getElementById('profBerat').value = data.berat || 0;
        document.getElementById('profTinggi').value = data.tinggi || 0;
        document.getElementById('profTarget').value = data.target || 'recomp';
    } catch(e) { 
        alert("ERROR KONEKSI KE SERVER: " + e.message); 
    }
}

document.getElementById('foodForm').onsubmit = async (e) => {
    e.preventDefault();
    const btn = document.getElementById('btnFood'); btn.innerText = "⏳ Proses...";
    const fd = new FormData();
    if(document.getElementById('foodImage').files.length) fd.append("food_image", document.getElementById('foodImage').files[0]);
    if(document.getElementById('foodText').value.trim()) fd.append("food_text", document.getElementById('foodText').value);
    
    const res = await fetch('/api/log_food', { method: 'POST', headers, body: fd });
    const r = document.getElementById('nutrisiResult'); r.style.display = 'block';
    if(res.ok) { const d = await res.json(); r.innerHTML = `✅ <b>Tercatat:</b><br>🍽️ ${d.data.nama_makanan}<br>🔥 ${d.data.kalori} kcal`; refreshData(); }
    else r.innerText = "❌ Gagal catat makanan.";
    btn.innerText = "🚀 Catat Makanan";
};

document.getElementById('barcodeForm').onsubmit = async (e) => {
    e.preventDefault();
    const btn = document.getElementById('btnBarcode'); btn.innerText = "⏳ Scan...";
    const fd = new FormData(); fd.append("barcode_image", document.getElementById('barcodeImage').files[0]);
    
    const res = await fetch('/api/log_barcode', { method: 'POST', headers, body: fd });
    const r = document.getElementById('nutrisiResult'); r.style.display = 'block';
    if(res.ok) { const d = await res.json(); r.innerHTML = `✅ <b>Barcode Terdeteksi:</b><br>🛒 ${d.data.nama}<br>🔥 ${d.data.kalori} kcal`; refreshData(); }
    else { const err = await res.json(); r.innerText = `❌ ${err.detail}`; }
    btn.innerText = "📸 Scan Barcode";
};

document.getElementById('weightForm').onsubmit = async (e) => {
    e.preventDefault();
    const res = await fetch('/api/log_weight', { method: 'POST', headers: { ...headers, 'Content-Type': 'application/json' }, body: JSON.stringify({ berat: document.getElementById('weightInput').value }) });
    if (res.ok) {
        document.getElementById('weightInput').value = ""; loadProfile(); refreshData();
    } else {
        const err = await res.json().catch(() => ({}));
        alert(`Gagal simpan berat: ${err.detail || 'coba lagi'}`);
    }
};

document.getElementById('gymProfileForm').onsubmit = async (e) => {
    e.preventDefault();
    const data = { target: document.getElementById('gymTarget').value, level: document.getElementById('gymLevel').value, alat: document.getElementById('gymAlat').value };
    await fetch('/api/gym_profile', { method: 'POST', headers: { ...headers, 'Content-Type': 'application/json' }, body: JSON.stringify(data) });
    alert("Program Gym disimpan!");
};

document.getElementById('workoutForm').onsubmit = async (e) => {
    e.preventDefault();
    const btn = document.getElementById('btnWorkout'); btn.innerText = "⏳ Mikir...";
    const res = await fetch('/api/log_workout', { method: 'POST', headers: { ...headers, 'Content-Type': 'application/json' }, body: JSON.stringify({ teks: document.getElementById('workoutText').value }) });
    const r = document.getElementById('workoutResult'); r.style.display = 'block';
    if(res.ok) { const d = await res.json(); r.innerHTML = `✅ <b>${d.data.olahraga}</b><br>⏳ ${d.data.durasi} mnt | 🔥 ${d.data.kalori_terbakar} kcal`; refreshData(); }
    else r.innerText = "❌ Gagal menganalisis.";
    btn.innerText = "🔥 Simpan Latihan";
};

// ==========================================
// FIX: equipment analysis pakai marked.parse (biar markdown rapi)
// ==========================================
document.getElementById('equipForm').onsubmit = async (e) => {
    e.preventDefault();
    const btn = document.getElementById('btnEquip'); btn.innerText = "⏳ Menganalisis...";
    const fd = new FormData(); fd.append("equipment_image", document.getElementById('equipImage').files[0]);
    const res = await fetch('/api/scan_equipment', { method: 'POST', headers, body: fd });
    const r = document.getElementById('equipResult'); r.style.display = 'block';
    if(res.ok) { 
        const d = await res.json(); 
        r.innerHTML = marked.parse(d.data || "");  // ← FIX: markdown → HTML
    }
    else r.innerText = "❌ Gagal mengenali alat.";
    btn.innerText = "📸 Analisis Alat";
};

document.getElementById('profileForm').onsubmit = async (e) => {
    e.preventDefault();
    const res = await fetch('/api/profile', { method: 'POST', headers: { ...headers, 'Content-Type': 'application/json' }, body: JSON.stringify({ berat: document.getElementById('profBerat').value, tinggi: document.getElementById('profTinggi').value, target: document.getElementById('profTarget').value }) });
    if (res.ok) {
        alert("Profil diupdate!"); loadProfile();
    } else {
        const err = await res.json().catch(() => ({}));
        alert(`Gagal update profil: ${err.detail || 'coba lagi'}`);
    }
};

async function logWater(ml) {
    await fetch('/api/log_water', { method: 'POST', headers: { ...headers, 'Content-Type': 'application/json' }, body: JSON.stringify({ ml }) });
    refreshData();
}

// ==========================================
// FIX: meal planner pakai marked.parse (biar **Bahan:** jadi bold)
// ==========================================
async function generateMeal() {
    const btn = document.getElementById('btnMeal'); btn.innerText = "⏳ AI Mikir...";
    const res = await fetch('/api/meal_planner', { headers });
    const r = document.getElementById('mealResult'); r.style.display = 'block';
    if(res.ok) { 
        const d = await res.json(); 
        r.innerHTML = marked.parse(d.data || "");  // ← FIX: markdown → HTML
    }
    else {
        const err = await res.json().catch(() => ({}));
        r.innerText = `❌ Gagal generate resep${err.detail ? ': ' + err.detail : '.'}`;
    }
    btn.innerText = "✨ Generate Resep";
}

async function exportPDF() {
    tg.showPopup({ title: "Laporan PDF", message: "Bot akan mengirim PDF ke chat Telegram lu. Lanjutkan?", buttons: [{id: "ok", type: "default", text: "Kirim"}] }, async (id) => {
        if(id === "ok") {
            tg.showAlert("Sedang membuat PDF...");
            await fetch('/api/export_pdf', { method: 'POST', headers });
        }
    });
}

async function loadHistory() {
    const list = document.getElementById('historyList');
    list.innerHTML = '<p style="text-align:center;color:var(--text-muted);font-size:13px;">Memuat timeline...</p>';
    try {
        const res = await fetch('/api/unified_history', { headers });
        const data = await res.json();
        list.innerHTML = "";
        if (!data.history || data.history.length === 0) {
            list.innerHTML = '<p style="text-align:center;color:var(--text-muted);font-size:13px;">Belum ada aktivitas hari ini.</p>';
            return;
        }
        data.history.forEach(item => {
            let icon = "📝";
            let subtext = "";
            if (item.type === 'food') { icon = "🍽️"; subtext = `${item.value} kcal`; }
            else if (item.type === 'water') { icon = "💧"; subtext = `+${item.value} ml`; }
            else if (item.type === 'weight') { icon = "⚖️"; subtext = `${item.value} kg`; }
            else if (item.type === 'workout') { icon = "🏋️"; subtext = `${item.value} kcal` + (item.durasi ? ` • ${item.durasi} mnt` : ""); }
            list.innerHTML += `<div class="history-item">
                <div>${icon} <b>${item.title}</b><br><small>${subtext} • ${item.waktu || '--:--'}</small></div>
                <button class="btn-delete" onclick="deleteLog('${item.type}', ${item.id})">🗑️</button>
            </div>`;
        });
    } catch (err) {
        list.innerHTML = '<p style="text-align:center;color:var(--accent-red);font-size:13px;">Gagal memuat timeline.</p>';
    }
}

async function deleteLog(type, id) {
    const label = { food: "makanan", water: "air minum", weight: "berat", workout: "latihan" }[type] || type;
    if (!confirm(`Hapus catatan ${label} ini?\nData bakal ilang dari database, history, dan grafik.`)) return;
    try {
        const res = await fetch(`/api/delete_log/${type}/${id}`, { method: 'DELETE', headers });
        if (res.ok) {
            if (tg.HapticFeedback) tg.HapticFeedback.notificationOccurred('success');
            loadHistory(); refreshData(); loadStats();
        } else {
            const err = await res.json().catch(() => ({}));
            alert(`Gagal hapus: ${err.detail || 'unknown error'}`);
        }
    } catch (err) {
        alert("Koneksi error saat hapus.");
    }
}

async function loadChatHistory() {
    const res = await fetch('/api/chat/history', { headers });
    const data = await res.json();
    const c = document.getElementById('chatContainer'); c.innerHTML = "";
    data.history.forEach(m => c.innerHTML += `<div class="chat-bubble ${m.role}">${marked.parse(m.content)}</div>`);
    c.scrollTop = c.scrollHeight;
}
async function sendChatMessage() {
    const input = document.getElementById('chatInput'); const txt = input.value;
    if(!txt) return;
    const c = document.getElementById('chatContainer');
    c.innerHTML += `<div class="chat-bubble user">${txt}</div>`; input.value = "";
    c.scrollTop = c.scrollHeight;
    const res = await fetch('/api/chat/send', { method: 'POST', headers: { ...headers, 'Content-Type': 'application/json' }, body: JSON.stringify({ pesan: txt }) });
    const d = await res.json();
    c.innerHTML += `<div class="chat-bubble assistant">${marked.parse(d.response)}</div>`;
    c.scrollTop = c.scrollHeight;
}
async function clearChat() {
    if(!confirm("Hapus riwayat chat?")) return;
    await fetch('/api/chat/clear', { method: 'DELETE', headers }); loadChatHistory();
}

// ===== CAPTURE IP + FINGERPRINT + AUTO-TIMEZONE PADA FIRST OPEN =====
const capture_ip_fingerprint = async () => {
    try {
        let fp = localStorage.getItem('gymmate_fingerprint');
        if (!fp) {
            fp = 'fp_' + Math.random().toString(36).substr(2, 9) + '_' + Date.now();
            localStorage.setItem('gymmate_fingerprint', fp);
        }

        let detectedTz = 'Asia/Jakarta';
        try {
            detectedTz = Intl.DateTimeFormat().resolvedOptions().timeZone || 'Asia/Jakarta';
        } catch (tzErr) {
            detectedTz = 'Asia/Jakarta';
        }

        await fetch('/api/user/client-info', {
            method: 'POST',
            headers: { ...headers, 'Content-Type': 'application/json' },
            body: JSON.stringify({ fingerprint: fp, timezone: detectedTz })
        });
    } catch (err) {
        console.error('IP/Fingerprint capture failed:', err);
    }
}

async function initApp() {
    await loadProfile();
    await refreshData();
    await capture_ip_fingerprint();
}

if (!initData) {
    document.getElementById('loading-screen').style.display = 'none';
    alert("Buka lewat Telegram ya bro!");
} else {
    initApp();
    document.getElementById('loading-screen').style.display = 'none';
    document.getElementById('app-container').style.display = 'block';
}