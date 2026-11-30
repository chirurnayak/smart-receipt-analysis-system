import { useState, type FormEvent } from 'react'
import {
  createCategory,
  deleteCategory,
  getErrorMessage,
  updateCategory,
  type ReceiptCategory,
} from '../services/backend'

interface CategoriesPanelProps {
  categories: ReceiptCategory[]
  onChanged: () => void
}

const EMPTY_CATEGORY = { name: '', description: '', color: '#2859e8' }

function CategoriesPanel({ categories, onChanged }: CategoriesPanelProps) {
  const [form, setForm] = useState(EMPTY_CATEGORY)
  const [editingId, setEditingId] = useState<number | null>(null)
  const [busy, setBusy] = useState(false)
  const [error, setError] = useState('')

  function startEditing(category: ReceiptCategory) {
    setEditingId(category.id)
    setForm({ name: category.name, description: category.description, color: category.color })
    setError('')
  }

  function cancelEditing() {
    setEditingId(null)
    setForm(EMPTY_CATEGORY)
    setError('')
  }

  async function saveCategory(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    setBusy(true)
    setError('')
    try {
      if (editingId === null) await createCategory(form)
      else await updateCategory(editingId, form)
      cancelEditing()
      onChanged()
    } catch (requestError) {
      setError(getErrorMessage(requestError, 'Could not save this category.'))
    } finally {
      setBusy(false)
    }
  }

  async function removeCategory(category: ReceiptCategory) {
    if (!window.confirm(`Delete "${category.name}"? Receipts in this category will become uncategorized.`)) return
    setBusy(true)
    setError('')
    try {
      await deleteCategory(category.id)
      if (editingId === category.id) cancelEditing()
      onChanged()
    } catch (requestError) {
      setError(getErrorMessage(requestError, 'Could not delete this category.'))
    } finally {
      setBusy(false)
    }
  }

  return (
    <section className="panel categories-panel">
      <div className="section-heading">
        <div>
          <h2>Receipt Categories</h2>
          <p>Create personal categories and assign them to receipts. Deleting a category keeps receipts intact.</p>
        </div>
      </div>
      {error && <div className="app-alert" role="alert">{error}</div>}
      <form className="category-form" onSubmit={event => void saveCategory(event)}>
        <label>
          Category name
          <input
            required
            maxLength={80}
            value={form.name}
            onChange={event => setForm(current => ({ ...current, name: event.target.value }))}
            placeholder="e.g. Groceries"
          />
        </label>
        <label>
          Description
          <input
            maxLength={500}
            value={form.description}
            onChange={event => setForm(current => ({ ...current, description: event.target.value }))}
            placeholder="Optional"
          />
        </label>
        <label className="category-color-label">
          Color
          <input
            type="color"
            value={form.color}
            onChange={event => setForm(current => ({ ...current, color: event.target.value }))}
            aria-label="Category color"
          />
        </label>
        <button className="primary-button" type="submit" disabled={busy}>
          {busy ? 'Saving…' : editingId === null ? '＋ Add category' : 'Save changes'}
        </button>
        {editingId !== null && (
          <button className="secondary-button" type="button" disabled={busy} onClick={cancelEditing}>
            Cancel
          </button>
        )}
      </form>

      <div className="category-list">
        {categories.map(category => (
          <article className="category-card" key={category.id}>
            <span className="category-swatch" style={{ backgroundColor: category.color }} />
            <div>
              <strong>{category.name}</strong>
              <p>{category.description || 'No description'}</p>
            </div>
            <button className="text-button" type="button" disabled={busy} onClick={() => startEditing(category)}>
              Edit
            </button>
            <button className="text-button danger-text" type="button" disabled={busy} onClick={() => void removeCategory(category)}>
              Delete
            </button>
          </article>
        ))}
        {categories.length === 0 && <div className="empty-state">No categories yet. Add one above.</div>}
      </div>
    </section>
  )
}

export default CategoriesPanel
