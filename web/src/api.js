const BASE = import.meta.env.VITE_API_BASE || ''
const KEY = 'his.token'

export function getToken() {
  return localStorage.getItem(KEY) || ''
}
export function setToken(t) {
  if (t) localStorage.setItem(KEY, t)
  else localStorage.removeItem(KEY)
}

async function request(path, { method = 'GET', body, form } = {}) {
  const headers = {}
  const token = getToken()
  if (token) headers.Authorization = `Bearer ${token}`
  let payload
  if (form) payload = form
  else if (body !== undefined) {
    headers['Content-Type'] = 'application/json'
    payload = JSON.stringify(body)
  }
  const res = await fetch(BASE + path, { method, headers, body: payload })
  const text = await res.text()
  let data = null
  try { data = text ? JSON.parse(text) : null } catch { data = { detail: text } }
  if (!res.ok) {
    const err = new Error((data && data.detail) || `请求失败（${res.status}）`)
    err.status = res.status
    err.data = data
    throw err
  }
  return data
}

export const api = {
  login: (username, password, captchaId = '', captchaCode = '') =>
    request('/api/auth/login', { method: 'POST', body: { username, password, captchaId, captchaCode } }),
  getCaptcha: () => request('/api/auth/captcha'),
  me: () => request('/api/auth/me'),
  demoAccounts: () => request('/api/auth/demo-accounts'),
  resetCode: (username) => request('/api/auth/reset/code', { method: 'POST', body: { username } }),
  selfReset: (payload) => request('/api/auth/reset', { method: 'POST', body: payload }),
  dicts: () => request('/api/dicts'),
  patients: (status) => request(`/api/patients${status ? `?status=${encodeURIComponent(status)}` : ''}`),
  patient: (id) => request(`/api/patients/${id}`),
  history: (id) => request(`/api/patients/${id}/history`),
  trend: (id, code) => request(`/api/patients/${id}/trend?code=${encodeURIComponent(code)}`),
  admissions: (patientId) => request(`/api/admissions${patientId ? `?patient_id=${encodeURIComponent(patientId)}` : ''}`),
  createAdmission: (payload) => request('/api/admissions', { method: 'POST', body: payload }),
  cancelAdmission: (id, reason) => request(`/api/admissions/${id}/cancel`, { method: 'POST', body: { reason } }),
  admitPatient: (id) => request(`/api/admissions/${id}/admit`, { method: 'POST' }),
  surgeries: (patientId) => request(`/api/surgeries${patientId ? `?patient_id=${encodeURIComponent(patientId)}` : ''}`),
  createSurgery: (payload) => request('/api/surgeries', { method: 'POST', body: payload }),
  cancelSurgery: (id, reason) => request(`/api/surgeries/${id}/cancel`, { method: 'POST', body: { reason } }),
  scheduleSurgery: (id) => request(`/api/surgeries/${id}/schedule`, { method: 'POST' }),
  transfers: (patientId) => request(`/api/transfers${patientId ? `?patient_id=${encodeURIComponent(patientId)}` : ''}`),
  createTransfer: (payload) => request('/api/transfers', { method: 'POST', body: payload }),
  cancelTransfer: (id, reason) => request(`/api/transfers/${id}/cancel`, { method: 'POST', body: { reason } }),
  receiveTransfer: (id) => request(`/api/transfers/${id}/receive`, { method: 'POST' }),
  drugConsult: (code) => request(`/api/drugs/${code}/consult`),
  drugStock: () => request('/api/drugs/stock'),
  review: (payload) => request('/api/review', { method: 'POST', body: payload }),
  createVisit: (payload) => request('/api/visits', { method: 'POST', body: payload }),
  voidRx: (id, reason) => request(`/api/prescriptions/${id}/void`, { method: 'POST', body: { reason } }),
  templates: () => request('/api/templates'),
  saveTemplate: (payload) => request('/api/templates', { method: 'POST', body: payload }),
  deleteTemplate: (id) => request(`/api/templates/${id}`, { method: 'DELETE' }),
  dashboard: () => request('/api/dashboard'),
  dashboardDetail: (kind) => request(`/api/dashboard/detail?kind=${kind}`),
  audit: (params = {}) => {
    const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v)).toString()
    return request(`/api/admin/audit${q ? `?${q}` : ''}`)
  },
  users: () => request('/api/admin/users'),
  createUser: (payload) => request('/api/admin/users', { method: 'POST', body: payload }),
  updateUser: (id, payload) => request(`/api/admin/users/${id}`, { method: 'PATCH', body: payload }),
  resetUserPassword: (id, password = '') =>
    request(`/api/admin/users/${id}/reset-password`, { method: 'POST', body: { password } }),
  importCsv: (file, encoding) => {
    const fd = new FormData()
    fd.append('file', file)
    return request(`/api/admin/drugs/import?encoding=${encoding}`, { method: 'POST', form: fd })
  },
  triage: (symptoms) => request('/api/triage', { method: 'POST', body: { symptoms } }),
  aiStatus: () => request('/api/ai/status'),
  assistant: (question, patientId) =>
    request('/api/assistant', { method: 'POST', body: { question, patientId: patientId || null } }),
  // 挂号 / 号源 / 收费
  departments: () => request('/api/departments'),
  createDepartment: (payload) => request('/api/departments', { method: 'POST', body: payload }),
  schedules: (params = {}) => {
    const q = new URLSearchParams(Object.entries(params).filter(([, v]) => v)).toString()
    return request(`/api/schedules${q ? `?${q}` : ''}`)
  },
  createSchedule: (payload) => request('/api/schedules', { method: 'POST', body: payload }),
  registrations: () => request('/api/registrations'),
  createRegistration: (payload) => request('/api/registrations', { method: 'POST', body: payload }),
  refundRegistration: (id, reason) => request(`/api/registrations/${id}/refund`, { method: 'POST', body: { reason } }),
  charges: () => request('/api/charges'),
  createCharge: (payload) => request('/api/charges', { method: 'POST', body: payload }),
  refundCharge: (id, reason) => request(`/api/charges/${id}/refund`, { method: 'POST', body: { reason } }),
  pendingPrescriptions: () => request('/api/dashboard/detail?kind=prescriptions'),
}
