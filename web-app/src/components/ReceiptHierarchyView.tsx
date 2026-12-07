import { useMemo, useState } from 'react'
import {
  AlertTriangle,
  ChevronDown,
  ChevronRight,
  Download,
  Edit3,
  FileText,
  Folder,
  FolderOpen,
  ScanSearch,
  Trash2,
} from 'lucide-react'
import {
  getErrorMessage,
  updateReceiptEntity,
  type Receipt,
  type ReceiptCategory,
} from '../services/backend'

interface ReceiptHierarchyViewProps {
  receipts: Receipt[]
  categories: ReceiptCategory[]
  selectedReceiptIds: number[]
  actionLoading: string
  onToggleReceipt: (receiptId: number, checked: boolean) => void
  onToggleMany: (receiptIds: number[], checked: boolean) => void
  onReviewReceipt: (receiptId: number) => void
  onDownloadReceipt: (receipt: Receipt) => void
  onDeleteReceipt: (receipt: Receipt) => void
  onExportEntityPdf: (receiptIds: number[], entityName: string) => Promise<void>
  onExportCategoryPdf: (categoryId: number | null, categoryName: string, receiptIds: number[]) => Promise<void>
  onEntityUpdated: () => void
}

interface EntityBucket {
  key: string
  entityGroupId: number | null
  entityName: string
  isMissing: boolean
  receipts: Receipt[]
}

interface CategoryBucket {
  key: string
  categoryId: number | null
  categoryName: string
  color: string
  receiptCount: number
  entities: EntityBucket[]
}

export default function ReceiptHierarchyView({
  receipts,
  categories,
  selectedReceiptIds,
  actionLoading,
  onToggleReceipt,
  onToggleMany,
  onReviewReceipt,
  onDownloadReceipt,
  onDeleteReceipt,
  onExportEntityPdf,
  onExportCategoryPdf,
  onEntityUpdated,
}: ReceiptHierarchyViewProps) {
  const [collapsedCategories, setCollapsedCategories] = useState<Record<string, boolean>>({})
  const [collapsedEntities, setCollapsedEntities] = useState<Record<string, boolean>>({})
  const [editingReceiptId, setEditingReceiptId] = useState<number | null>(null)
  const [entityDraft, setEntityDraft] = useState('')
  const [savingEntity, setSavingEntity] = useState(false)
  const [entityError, setEntityError] = useState('')

  const categoryColorById = useMemo(() => {
    const map = new Map<number, string>()
    for (const cat of categories) map.set(cat.id, cat.color)
    return map
  }, [categories])

  const hierarchy = useMemo<CategoryBucket[]>(() => {
    const catMap = new Map<string, {
      categoryId: number | null
      categoryName: string
      color: string
      entityMap: Map<string, EntityBucket>
      receiptCount: number
    }>()

    for (const receipt of receipts) {
      const catKey = receipt.category_id !== null ? `cat:${receipt.category_id}` : 'cat:none'
      if (!catMap.has(catKey)) {
        catMap.set(catKey, {
          categoryId: receipt.category_id,
          categoryName: receipt.category_name || 'Uncategorized',
          color: receipt.category_id !== null ? (categoryColorById.get(receipt.category_id) ?? '#C0A24A') : '#8C7350',
          entityMap: new Map(),
          receiptCount: 0,
        })
      }
      const catBucket = catMap.get(catKey)!
      catBucket.receiptCount += 1

      const isMissing = Boolean(receipt.entity_missing) || (
        receipt.entity_group_id === null && receipt.processing_status === 'processed'
      )
      const entityName = receipt.entity_name
        || (receipt.processing_status === 'processed' ? 'Unknown Entity' : 'Pending OCR')
      const entityKey = receipt.entity_group_id !== null
        ? `${catKey}:ent:${receipt.entity_group_id}`
        : `${catKey}:ent:${entityName.toLowerCase()}`

      if (!catBucket.entityMap.has(entityKey)) {
        catBucket.entityMap.set(entityKey, {
          key: entityKey,
          entityGroupId: receipt.entity_group_id,
          entityName,
          isMissing,
          receipts: [],
        })
      }
      catBucket.entityMap.get(entityKey)!.receipts.push(receipt)
    }

    return Array.from(catMap.entries())
      .map(([key, bucket]) => ({
        key,
        categoryId: bucket.categoryId,
        categoryName: bucket.categoryName,
        color: bucket.color,
        receiptCount: bucket.receiptCount,
        entities: Array.from(bucket.entityMap.values()).sort((a, b) => {
          if (a.isMissing !== b.isMissing) return a.isMissing ? 1 : -1
          return a.entityName.localeCompare(b.entityName)
        }),
      }))
      .sort((a, b) => {
        if ((a.categoryId === null) !== (b.categoryId === null)) {
          return a.categoryId === null ? 1 : -1
        }
        return a.categoryName.localeCompare(b.categoryName)
      })
  }, [receipts, categoryColorById])

  async function saveEntityRename(receiptId: number) {
    const trimmed = entityDraft.trim()
    if (!trimmed) {
      setEntityError('Entity name cannot be empty.')
      return
    }
    setSavingEntity(true)
    setEntityError('')
    try {
      await updateReceiptEntity(receiptId, trimmed)
      setEditingReceiptId(null)
      setEntityDraft('')
      onEntityUpdated()
    } catch (error) {
      setEntityError(getErrorMessage(error, 'Could not update entity name.'))
    } finally {
      setSavingEntity(false)
    }
  }

  if (hierarchy.length === 0) {
    return (
      <div className="empty-state">
        No receipts match your current filters.
      </div>
    )
  }

  return (
    <div className="hierarchy-container">
      {entityError && <div className="app-alert" role="alert">{entityError}</div>}
      {hierarchy.map(category => {
        const isCategoryCollapsed = Boolean(collapsedCategories[category.key])
        const categoryReceiptIds = category.entities.flatMap(ent => ent.receipts.map(r => r.id))
        const allCatSelected = categoryReceiptIds.length > 0 && categoryReceiptIds.every(id => selectedReceiptIds.includes(id))

        return (
          <div className="hierarchy-category-card" key={category.key}>
            <div className="hierarchy-category-header">
              <div className="hierarchy-title-group">
                <input
                  type="checkbox"
                  aria-label={`Select all receipts in ${category.categoryName}`}
                  checked={allCatSelected}
                  onChange={event => onToggleMany(categoryReceiptIds, event.target.checked)}
                />
                <button
                  type="button"
                  className="hierarchy-toggle-btn"
                  onClick={() => setCollapsedCategories(c => ({ ...c, [category.key]: !isCategoryCollapsed }))}
                >
                  {isCategoryCollapsed ? <ChevronRight size={16} /> : <ChevronDown size={16} />}
                  {isCategoryCollapsed ? <Folder size={16} color={category.color} /> : <FolderOpen size={16} color={category.color} />}
                  <strong>{category.categoryName}</strong>
                </button>
                <span className="nav-badge tabular-nums">{category.entities.length} entities · {category.receiptCount} receipts</span>
              </div>
              <button
                type="button"
                className="secondary-button"
                style={{ padding: '6px 10px', fontSize: '12px' }}
                disabled={actionLoading !== ''}
                onClick={() => void onExportCategoryPdf(category.categoryId, category.categoryName, categoryReceiptIds)}
              >
                <FileText size={13} /> Export Category PDF
              </button>
            </div>

            {!isCategoryCollapsed && (
              <div className="hierarchy-entities">
                {category.entities.map(entity => {
                  const isEntityCollapsed = Boolean(collapsedEntities[entity.key])
                  const entityReceiptIds = entity.receipts.map(r => r.id)
                  const allEntitySelected = entityReceiptIds.every(id => selectedReceiptIds.includes(id))

                  return (
                    <div className="hierarchy-entity-card" key={entity.key}>
                      <div className="hierarchy-entity-header">
                        <div className="hierarchy-title-group">
                          <input
                            type="checkbox"
                            aria-label={`Select all receipts for ${entity.entityName}`}
                            checked={allEntitySelected}
                            onChange={event => onToggleMany(entityReceiptIds, event.target.checked)}
                          />
                          <button
                            type="button"
                            className="hierarchy-toggle-btn"
                            onClick={() => setCollapsedEntities(c => ({ ...c, [entity.key]: !isEntityCollapsed }))}
                          >
                            {isEntityCollapsed ? <ChevronRight size={15} /> : <ChevronDown size={15} />}
                            <span>{entity.entityName}</span>
                          </button>
                          <span className="period-tag tabular-nums">{entity.receipts.length} receipt(s)</span>
                          {entity.isMissing && (
                            <span className="status-badge pending" style={{ padding: '2px 8px', fontSize: '11px' }}>
                              <AlertTriangle size={12} /> Needs entity review
                            </span>
                          )}
                        </div>
                        <button
                          type="button"
                          className="text-button"
                          disabled={actionLoading !== ''}
                          onClick={() => void onExportEntityPdf(entityReceiptIds, entity.entityName)}
                        >
                          <FileText size={13} /> Export Entity PDF
                        </button>
                      </div>

                      {!isEntityCollapsed && (
                        <ul className="hierarchy-receipt-list">
                          {entity.receipts.map(receipt => {
                            const isEditing = editingReceiptId === receipt.id
                            const busy = actionLoading === `delete-receipt-${receipt.id}`
                            return (
                              <li className="hierarchy-receipt-row" key={receipt.id}>
                                <div className="hierarchy-receipt-main">
                                  <input
                                    type="checkbox"
                                    aria-label={`Select ${receipt.original_filename}`}
                                    checked={selectedReceiptIds.includes(receipt.id)}
                                    onChange={event => onToggleReceipt(receipt.id, event.target.checked)}
                                  />
                                  <div className="hierarchy-receipt-meta">
                                    <strong>{receipt.original_filename}</strong>
                                    <span className="tabular-nums">
                                      Uploaded {new Date(receipt.upload_date).toLocaleDateString('en-IN')} ·{' '}
                                      <span className={`status-badge ${receipt.processing_status === 'processed' ? 'verified' : receipt.processing_status === 'failed' ? 'failed' : 'pending'}`} style={{ padding: '1px 6px', fontSize: '10px' }}>
                                        <span />{receipt.processing_status}
                                      </span>
                                    </span>
                                  </div>
                                </div>

                                {isEditing ? (
                                  <div className="hierarchy-entity-edit">
                                    <input
                                      type="text"
                                      className="filter-input"
                                      placeholder="Enter entity / temple / vendor name"
                                      value={entityDraft}
                                      onChange={event => setEntityDraft(event.target.value)}
                                    />
                                    <button
                                      type="button"
                                      className="primary-button"
                                      style={{ padding: '6px 10px', fontSize: '12px' }}
                                      disabled={savingEntity}
                                      onClick={() => void saveEntityRename(receipt.id)}
                                    >
                                      {savingEntity ? 'Saving…' : 'Save'}
                                    </button>
                                    <button
                                      type="button"
                                      className="text-button"
                                      onClick={() => {
                                        setEditingReceiptId(null)
                                        setEntityDraft('')
                                        setEntityError('')
                                      }}
                                    >
                                      Cancel
                                    </button>
                                  </div>
                                ) : (
                                  <div className="row-actions">
                                    <button
                                      type="button"
                                      className="text-button"
                                      onClick={() => {
                                        setEditingReceiptId(receipt.id)
                                        setEntityDraft(receipt.entity_missing ? '' : (receipt.entity_name || ''))
                                        setEntityError('')
                                      }}
                                    >
                                      <Edit3 size={13} /> Edit Entity
                                    </button>
                                    <button
                                      type="button"
                                      className="text-button"
                                      onClick={() => onReviewReceipt(receipt.id)}
                                    >
                                      <ScanSearch size={13} /> OCR Review
                                    </button>
                                    <button
                                      type="button"
                                      className="text-button"
                                      onClick={() => onDownloadReceipt(receipt)}
                                    >
                                      <Download size={13} /> Download
                                    </button>
                                    <button
                                      type="button"
                                      className="text-button danger-text"
                                      disabled={busy}
                                      onClick={() => onDeleteReceipt(receipt)}
                                    >
                                      <Trash2 size={13} /> Delete
                                    </button>
                                  </div>
                                )}
                              </li>
                            )
                          })}
                        </ul>
                      )}
                    </div>
                  )
                })}
              </div>
            )}
          </div>
        )
      })}
    </div>
  )
}
