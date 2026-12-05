import { Calendar, Cpu, LogOut, Mail, ShieldCheck, Sparkles, User as UserIcon } from 'lucide-react'
import type { User } from '../services/backend'

interface SettingsPanelProps {
  user: User
  receiptCount: number
  categoryCount: number
  transactionCount: number
  savingPreference: boolean
  onToggleGeminiOcr: (enabled: boolean) => Promise<void>
  onSignOut: () => void
}

function SettingsPanel({
  user,
  receiptCount,
  categoryCount,
  transactionCount,
  savingPreference,
  onToggleGeminiOcr,
  onSignOut,
}: SettingsPanelProps) {
  return (
    <div className="page-enter" style={{ display: 'grid', gap: '20px' }}>
      <div className="analytics-grid-equal">
        <section className="panel">
          <div className="section-heading">
            <div>
              <h2>Account Profile</h2>
              <p>Authenticated workspace identity and session details</p>
            </div>
            <span className="status-badge verified"><span />Active Session</span>
          </div>

          <div style={{ display: 'grid', gap: '14px', marginTop: '18px' }}>
            <div style={{ display: 'flex', alignItems: 'center', gap: '14px', padding: '14px', borderRadius: '12px', background: '#18181b', border: '1px solid rgba(255,255,255,0.07)' }}>
              <div className="avatar" style={{ width: '48px', height: '48px', fontSize: '18px' }}>
                {user.name.charAt(0).toUpperCase()}
              </div>
              <div style={{ minWidth: 0 }}>
                <div style={{ fontSize: '15px', fontWeight: 700, color: '#f5f5f5' }}>{user.name}</div>
                <div style={{ fontSize: '12.5px', color: '#a1a1aa', display: 'flex', alignItems: 'center', gap: '6px', marginTop: '3px' }}>
                  <Mail size={13} /> {user.email}
                </div>
              </div>
            </div>

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(2, minmax(0, 1fr))', gap: '10px' }}>
              <div style={{ padding: '12px', borderRadius: '10px', background: '#18181b', border: '1px solid rgba(255,255,255,0.06)' }}>
                <div style={{ fontSize: '11px', color: '#a1a1aa', display: 'flex', alignItems: 'center', gap: '5px' }}>
                  <UserIcon size={12} /> Account ID
                </div>
                <div className="tabular-nums" style={{ fontSize: '14px', fontWeight: 700, color: '#f5f5f5', marginTop: '4px' }}>
                  #{user.id}
                </div>
              </div>
              <div style={{ padding: '12px', borderRadius: '10px', background: '#18181b', border: '1px solid rgba(255,255,255,0.06)' }}>
                <div style={{ fontSize: '11px', color: '#a1a1aa', display: 'flex', alignItems: 'center', gap: '5px' }}>
                  <Calendar size={12} /> Member Since
                </div>
                <div className="tabular-nums" style={{ fontSize: '14px', fontWeight: 700, color: '#f5f5f5', marginTop: '4px' }}>
                  {new Date(user.created_at).toLocaleDateString('en-IN', { day: 'numeric', month: 'short', year: 'numeric' })}
                </div>
              </div>
            </div>

            <div style={{ display: 'flex', justifyContent: 'flex-end', paddingTop: '6px' }}>
              <button type="button" className="secondary-button danger-text" onClick={onSignOut}>
                <LogOut size={15} /> Sign Out
              </button>
            </div>
          </div>
        </section>

        <section className="panel">
          <div className="section-heading">
            <div>
              <h2>OCR Engine Preferences</h2>
              <p>Control how uploaded receipts are processed and parsed</p>
            </div>
            <span className="period-tag">
              {user.gemini_ocr_enabled ? 'Cloud + Local' : 'Local Only'}
            </span>
          </div>

          <div style={{ display: 'grid', gap: '14px', marginTop: '18px' }}>
            <label
              style={{
                display: 'flex',
                alignItems: 'flex-start',
                justifyContent: 'space-between',
                gap: '14px',
                padding: '16px',
                borderRadius: '12px',
                background: user.gemini_ocr_enabled ? 'rgba(230, 57, 70, 0.08)' : '#18181b',
                border: user.gemini_ocr_enabled ? '1px solid rgba(230, 57, 70, 0.35)' : '1px solid rgba(255,255,255,0.08)',
                cursor: 'pointer',
              }}
            >
              <div style={{ display: 'flex', gap: '12px' }}>
                <div className="stat-icon crimson" style={{ width: '36px', height: '36px' }}>
                  <Sparkles size={16} />
                </div>
                <div>
                  <div style={{ fontSize: '13.5px', fontWeight: 700, color: '#f5f5f5' }}>
                    Automatic Gemini Cloud OCR
                  </div>
                  <p style={{ margin: '4px 0 0', fontSize: '12px', color: '#a1a1aa', lineHeight: 1.5 }}>
                    Send uploaded receipts to Google Gemini for high-accuracy multi-language structured extraction. Disable to fall back to local OCR engines.
                  </p>
                </div>
              </div>
              <input
                type="checkbox"
                checked={user.gemini_ocr_enabled}
                disabled={savingPreference}
                onChange={e => void onToggleGeminiOcr(e.target.checked)}
                aria-label="Enable automatic Gemini cloud OCR"
                style={{ marginTop: '4px', flexShrink: 0 }}
              />
            </label>

            <div style={{ display: 'grid', gridTemplateColumns: 'repeat(3, minmax(0, 1fr))', gap: '10px' }}>
              <div style={{ padding: '12px', borderRadius: '10px', background: '#18181b', border: '1px solid rgba(255,255,255,0.06)' }}>
                <div style={{ fontSize: '11px', color: '#a1a1aa' }}>Receipts</div>
                <div className="tabular-nums" style={{ fontSize: '18px', fontWeight: 800, color: '#f5f5f5', marginTop: '4px' }}>{receiptCount}</div>
              </div>
              <div style={{ padding: '12px', borderRadius: '10px', background: '#18181b', border: '1px solid rgba(255,255,255,0.06)' }}>
                <div style={{ fontSize: '11px', color: '#a1a1aa' }}>Transactions</div>
                <div className="tabular-nums" style={{ fontSize: '18px', fontWeight: 800, color: '#f5f5f5', marginTop: '4px' }}>{transactionCount}</div>
              </div>
              <div style={{ padding: '12px', borderRadius: '10px', background: '#18181b', border: '1px solid rgba(255,255,255,0.06)' }}>
                <div style={{ fontSize: '11px', color: '#a1a1aa' }}>Categories</div>
                <div className="tabular-nums" style={{ fontSize: '18px', fontWeight: 800, color: '#f5f5f5', marginTop: '4px' }}>{categoryCount}</div>
              </div>
            </div>

            <div style={{ display: 'flex', alignItems: 'center', gap: '10px', padding: '11px 14px', borderRadius: '10px', background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.06)', fontSize: '12px', color: '#a1a1aa' }}>
              <Cpu size={15} color="#ff6b70" />
              <span>Local fallback engines (Tesseract / PaddleOCR) remain available whenever Cloud OCR is disabled.</span>
            </div>
            <div style={{ display: 'flex', alignItems: 'center', gap: '10px', padding: '11px 14px', borderRadius: '10px', background: 'rgba(255,255,255,0.03)', border: '1px solid rgba(255,255,255,0.06)', fontSize: '12px', color: '#a1a1aa' }}>
              <ShieldCheck size={15} color="#4ade80" />
              <span>All receipts, templates, and financial records are isolated to your authenticated account.</span>
            </div>
          </div>
        </section>
      </div>
    </div>
  )
}

export default SettingsPanel
