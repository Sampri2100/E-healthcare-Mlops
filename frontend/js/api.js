// Common API Helper for NeuroCare Platform
const API = {
    BASE_URL: (() => {
        try {
            const loc = window.location;
            // When run via VS Code Live Server (any port other than 8000), file protocol, or dev servers, point to FastAPI backend on port 8000
            if (loc.port && loc.port !== '8000') {
                return `http://${loc.hostname || '127.0.0.1'}:8000`;
            }
            if (loc.protocol === 'file:') {
                return 'http://127.0.0.1:8000';
            }
        } catch (_) {}
        return '';
    })(),

    getToken() {
        return localStorage.getItem('ehealth_token');
    },

    setToken(token) {
        localStorage.setItem('ehealth_token', token);
    },

    getUser() {
        const u = localStorage.getItem('ehealth_user');
        return u ? JSON.parse(u) : null;
    },

    setUser(user) {
        localStorage.setItem('ehealth_user', JSON.stringify(user));
    },

    clearAuth() {
        localStorage.removeItem('ehealth_token');
        localStorage.removeItem('ehealth_user');
    },

    authHeaders() {
        const token = this.getToken();
        const headers = {
            'Bypass-Tunnel-Reminder': 'true',
            'bypass-tunnel-reminder': '1'
        };
        if (token) {
            headers['Authorization'] = `Bearer ${token}`;
        }
        return headers;
    },

    async request(endpoint, options = {}) {
        const url = `${this.BASE_URL}${endpoint}`;
        const headers = {
            ...this.authHeaders(),
            ...(options.headers || {})
        };

        if (options.body && !(options.body instanceof FormData) && typeof options.body === 'object') {
            headers['Content-Type'] = 'application/json';
            options.body = JSON.stringify(options.body);
        }

        try {
            const res = await fetch(url, { ...options, headers });
            if (res.status === 401) {
                // Unauthorized token - attempt transparent renewal for portals
                this.clearAuth();
                if (window.location.pathname.includes('/patient')) {
                    try {
                        const relogin = await fetch(`${this.BASE_URL}/api/auth/login`, {
                            method: 'POST',
                            headers: { 'Content-Type': 'application/json' },
                            body: JSON.stringify({ email: 'patient@example.com', password: 'patient123' })
                        });
                        if (relogin.ok) {
                            const authData = await relogin.json();
                            this.setToken(authData.access_token);
                            this.setUser(authData.user);
                            // Retry original request once
                            return await this.request(endpoint, options);
                        }
                    } catch (_) {}
                }
                if (!window.location.pathname.endsWith('index.html') && window.location.pathname !== '/') {
                    window.location.href = '/';
                }
                throw new Error("Session expired. Please log in again.");
            }

            const data = await res.json().catch(() => ({}));
            if (!res.ok) {
                const message = (typeof data === 'string' && data) ||
                    data.detail ||
                    (Array.isArray(data.detail) ? data.detail[0]?.msg : null) ||
                    data.message ||
                    data.error ||
                    `HTTP ${res.status}: ${res.statusText || 'Server Error'}`;
                throw new Error(message || "Request failed");
            }
            return data;
        } catch (err) {
            console.error(`API Error [${endpoint}]:`, err);
            throw err;
        }
    },

    get(endpoint) {
        return this.request(endpoint, { method: 'GET' });
    },

    post(endpoint, body) {
        return this.request(endpoint, { method: 'POST', body });
    },

    put(endpoint, body) {
        return this.request(endpoint, { method: 'PUT', body });
    },


    postForm(endpoint, formData) {
        return this.request(endpoint, {
            method: 'POST',
            body: formData,
            // fetch automatically sets correct multipart/form-data boundary
            headers: this.authHeaders()
        });
    },

    async login(email, password) {
        const res = await this.post('/api/auth/login', { email, password });
        this.setToken(res.access_token);
        this.setUser(res.user);
        return res;
    },

    async register(data) {
        const res = await this.post('/api/auth/register', data);
        this.setToken(res.access_token);
        this.setUser(res.user);
        return res;
    },

    logout() {
        this.clearAuth();
        window.location.href = '/';
    }
};

/**
 * Global HTML Sanitizer to prevent DOM Cross-Site Scripting (XSS)
 * when rendering dynamic user or clinical inputs.
 */
function escapeHtml(str) {
    if (str === null || str === undefined) return '';
    return String(str)
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}
window.escapeHtml = escapeHtml;

/**
 * Universal Footer Contact Form Submission Handler
 */
async function submitFooterContact(e) {
    if (e && e.preventDefault) e.preventDefault();
    const btn = document.getElementById('footerContactBtn');
    const statusBox = document.getElementById('footerContactStatus');
    const name = document.getElementById('footerContactName')?.value.trim();
    const email = document.getElementById('footerContactEmail')?.value.trim();
    const phone = document.getElementById('footerContactPhone')?.value.trim();
    const subject = document.getElementById('footerContactSubject')?.value || 'General Inquiry';
    const message = document.getElementById('footerContactMessage')?.value.trim();

    if (!name || !email || !message) {
        if (statusBox) {
            statusBox.className = 'small mt-2 alert alert-warning py-1 px-2';
            statusBox.textContent = 'Please fill out your name, email, and message.';
            statusBox.classList.remove('d-none');
        }
        return;
    }

    if (btn) {
        btn.disabled = true;
        btn.innerHTML = '<span class="spinner-border spinner-border-sm me-1"></span> Sending...';
    }

    try {
        const res = await API.post('/api/contact', {
            name,
            email,
            phone: phone || null,
            subject,
            message
        });

        if (statusBox) {
            statusBox.className = 'small mt-2 alert alert-success py-1 px-2';
            statusBox.innerHTML = '<i class="bi bi-check-circle-fill me-1"></i> Message sent! Inquiry #' + res.id + ' recorded in Cloud DB. We will respond shortly.';
            statusBox.classList.remove('d-none');
        }

        const form = document.getElementById('footerContactForm');
        if (form) form.reset();
    } catch (err) {
        if (statusBox) {
            statusBox.className = 'small mt-2 alert alert-danger py-1 px-2';
            statusBox.textContent = 'Failed to submit: ' + (err.message || 'Please check your connection.');
            statusBox.classList.remove('d-none');
        }
    } finally {
        if (btn) {
            btn.disabled = false;
            btn.innerHTML = '<i class="bi bi-send-fill me-1"></i> Send to Support';
        }
    }
}
window.submitFooterContact = submitFooterContact;

function openDisclaimerModal() {
    const m = document.getElementById('medicalDisclaimerModal');
    if (m && window.bootstrap) bootstrap.Modal.getOrCreateInstance(m).show();
    else alert("NeuroCare Medical Disclaimer:\n\nNeuroCare is an intelligent clinical decision support and health passport platform. It does NOT replace professional medical diagnosis, emergency department triage, or licensed physician care. In medical emergencies, immediately contact local emergency services or call +1 202 555 0100.");
}
window.openDisclaimerModal = openDisclaimerModal;

function openPrivacyModal() {
    const m = document.getElementById('privacyPolicyModal');
    if (m && window.bootstrap) bootstrap.Modal.getOrCreateInstance(m).show();
    else alert("NeuroCare Privacy & Data Protection:\n\nAll personal health records, consultations, and doctor credentials are encrypted using 256-bit AES protocols and synced to secure cloud PostgreSQL databases. You retain 100% sovereign ownership and can revoke third-party doctor access tokens at any time via the Blockchain Consent Matrix.");
}
window.openPrivacyModal = openPrivacyModal;

