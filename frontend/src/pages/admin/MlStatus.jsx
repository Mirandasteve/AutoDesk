import { useState } from 'react'
import { Link } from 'react-router-dom'
import { useAsync } from '../../hooks/useAsync.js'
import { adminApi } from '../../services/api'
import { formatPercent } from '../../utils/format.jsx'
import {
  Alert,
  Card,
  DataTable,
  DetailList,
  DetailSkeleton,
  ErrorState,
  KeyValue,
  PageHeader,
  SkeletonStats,
  StatCard,
} from '../../components/ui.jsx'
import {
  ActivityIcon,
  AlertTriangleIcon,
  ArrowRightIcon,
  CpuIcon,
  DatabaseIcon,
  FileTextIcon,
  LayersIcon,
  RefreshIcon,
  TargetIcon,
} from '../../components/icons.jsx'

/**
 * ML status panel.
 *
 * Shows the distinction between:
 * 1. Backend PyTorch inference.
 * 2. Browser-based DistilBERT ONNX INT8 inference.
 * 3. Evaluation metrics and ticket-routing diagnostics.
 */
export default function MlStatus() {
  const [period, setPeriod] = useState('all')

  const { data, loading, error, reload } = useAsync(
    () => adminApi.mlStatus(),
    []
  )

  const {
    data: telemetryData,
    loading: telemetryLoading,
    error: telemetryError,
    reload: reloadTelemetry,
  } = useAsync(() => adminApi.mlTelemetry(period), [period])

  if (loading) {
    return (
      <>
        <SkeletonStats />
        <div className="mt-6">
          <DetailSkeleton cards={[2]} />
        </div>
      </>
    )
  }

  if (error) {
    return <ErrorState error={error} onRetry={reload} />
  }

  const classifier = data?.classifier ?? {}
  const evaluation = data?.evaluation
  const routing = data?.routing_table ?? {}
  const training = data?.training

  // Live browser inference telemetry is stored separately from evaluation metrics.
  const telemetry = telemetryData ?? {}
  const telemetrySummary = telemetry.summary ?? {}
  const categoryDistribution = telemetry.category_distribution ?? []
  const recentEvents = telemetry.recent_events ?? []
  const eventCounts = telemetry.event_counts ?? {}
  const dailyTrends = telemetry.daily_trends ?? []
  const dailyCategoryDistribution = telemetry.daily_category_distribution ?? []
  const maxCategoryCount = Math.max(
    1,
    ...categoryDistribution.map((item) => Number(item.count) || 0)
  )

  const refreshAll = () => {
    reload()
    reloadTelemetry()
  }

  // This checks only the backend PyTorch classifier.
  const backendReal = classifier.source === 'distilbert'

  // Browser model configuration.
  // "Configured" does not mean every user's browser has loaded it yet.
  const browserModel = {
    name: 'autodesk-ticket-classifier-onnx-int8',
    engine: 'DistilBERT ONNX INT8',
    runtime: 'Transformers.js + ONNX Runtime Web',
    execution: 'WebAssembly (WASM)',
    size: 'Approximately 67.6 MB',
  }

  const fallbackRate =
    classifier.predictions > 0
      ? ((classifier.fallback_predictions ?? 0) /
          classifier.predictions) *
        100
      : 0

  return (
    <>
      <PageHeader
        eyebrow="Administration"
        title="Machine learning status"
        description="Live diagnostics for the backend classifier, browser-based AI model, evaluation metrics and ticket-routing engine."
        actions={
          <button
            type="button"
            className="btn-secondary"
            onClick={refreshAll}
          >
            <RefreshIcon className="h-4 w-4" />
            Refresh
          </button>
        }
      />

      {!backendReal && (
        <div className="mb-6">
          <Alert
            tone="info"
            title="Backend PyTorch model intentionally disabled"
          >
            The backend keyword fallback is enabled because the full
            PyTorch checkpoint is not loaded on the Render server.
            AutoDesk is configured to use browser-based DistilBERT
            ONNX INT8 for ticket classification. The Flask backend
            continues to handle validation, priority calculation,
            team assignment and database persistence.
          </Alert>
        </div>
      )}

      {/* Main ML statistics */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <StatCard
          label="Backend ML Engine"
          value={backendReal ? 'DistilBERT' : 'Fallback'}
          tone={backendReal ? 'success' : 'warning'}
          hint="PyTorch server inference"
          icon={CpuIcon}
        />

        <StatCard
          label="Browser ML Engine"
          value="DistilBERT ONNX"
          tone="success"
          hint="INT8 model Â· WASM"
          icon={ActivityIcon}
        />

        <StatCard
          label="Backend predictions"
          value={classifier.predictions ?? 0}
          tone="brand"
          hint={`${classifier.fallback_predictions ?? 0} via backend fallback`}
          icon={DatabaseIcon}
        />

        <StatCard
          label="Mean confidence"
          value={
            evaluation
              ? formatPercent(evaluation.mean_confidence)
              : 'â€”'
          }
          hint="Held-out evaluation split"
          icon={TargetIcon}
        />
      </div>

      {/* Browser-based ONNX model */}
      <div className="mt-6">
        <Card
          title="Browser-based AI classifier"
          subtitle="Configured primary ticket classification engine"
          icon={CpuIcon}
        >
          <DetailList>
            <KeyValue label="Configuration status">
              <span className="font-semibold text-emerald-600">
                Configured
              </span>
            </KeyValue>

            <KeyValue label="Model">
              {browserModel.name}
            </KeyValue>

            <KeyValue label="Engine">
              {browserModel.engine}
            </KeyValue>

            <KeyValue label="Runtime">
              {browserModel.runtime}
            </KeyValue>

            <KeyValue label="Execution">
              {browserModel.execution}
            </KeyValue>

            <KeyValue label="Model size">
              {browserModel.size}
            </KeyValue>
          </DetailList>

          <div className="panel mt-4">
            <p className="text-sm leading-relaxed text-ink-soft">
              The browser downloads and executes the quantized
              DistilBERT ONNX model using WebAssembly. The generated
              classification is sent to the Flask backend for
              validation, priority calculation, team assignment
              and database persistence.
            </p>
          </div>
        </Card>
      </div>

      {/* Backend checkpoint and evaluation report */}
      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <Card
          title="Backend checkpoint"
          subtitle="PyTorch classifier diagnostics on this server"
          icon={CpuIcon}
        >
          <DetailList>
            <KeyValue label="Model name">
              {classifier.model ?? 'Not loaded'}
            </KeyValue>

            <KeyValue label="Base model">
              {classifier.base_model ?? 'â€”'}
            </KeyValue>

            <KeyValue label="Path" mono>
              {classifier.model_path ?? 'â€”'}
            </KeyValue>

            <KeyValue label="Labels">
              {(classifier.labels ?? []).join(', ') || 'â€”'}
            </KeyValue>

            <KeyValue label="Max sequence length">
              {classifier.max_length ?? 'â€”'}
            </KeyValue>

            <KeyValue label="Fallback enabled">
              {classifier.allow_fallback ? 'yes' : 'no'}
            </KeyValue>

            <KeyValue label="Load error">
              {classifier.load_error ? (
                <span className="text-rose-600">
                  {classifier.load_error}
                </span>
              ) : (
                'none'
              )}
            </KeyValue>
          </DetailList>

          <div className="panel mt-4">
            <p className="micro-label">
              Backend fallback usage this process
            </p>

            <div className="mt-2 flex items-baseline gap-2">
              <span className="text-2xl font-semibold tracking-tight tabular-nums text-ink">
                {fallbackRate.toFixed(1)}%
              </span>

              <span className="text-xs text-ink-muted">
                of {classifier.predictions ?? 0} backend predictions
              </span>
            </div>

            <div className="mt-2.5 h-2 w-full overflow-hidden rounded-full bg-slate-200">
              <div
                className={`h-full rounded-full ${
                  fallbackRate > 0
                    ? 'bg-amber-500'
                    : 'bg-emerald-500'
                }`}
                style={{
                  width: `${Math.max(
                    2,
                    Math.min(100, fallbackRate)
                  )}%`,
                }}
              />
            </div>
          </div>
        </Card>

        <Card
          title="Evaluation report"
          subtitle={
            evaluation
              ? `Held-out split, ${evaluation.split_rows} rows`
              : 'No report available'
          }
          icon={FileTextIcon}
        >
          {evaluation ? (
            <>
              <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
                <Metric
                  label="Accuracy"
                  value={evaluation.accuracy}
                  tone="brand"
                />

                <Metric
                  label="Macro F1"
                  value={evaluation.macro_f1}
                  tone="accent"
                />

                <Metric
                  label="Weighted F1"
                  value={evaluation.weighted_f1}
                  tone="brand"
                />

                <Metric
                  label="Misclassified"
                  raw={evaluation.misclassified}
                  tone="warning"
                />
              </div>

              <div className="mt-5">
                <p className="micro-label mb-2">
                  Per-class breakdown
                </p>

                <div className="overflow-x-auto">
                  <table className="table">
                    <thead>
                      <tr>
                        <th scope="col">Class</th>
                        <th scope="col" className="text-right">
                          Precision
                        </th>
                        <th scope="col" className="text-right">
                          Recall
                        </th>
                        <th scope="col" className="text-right">
                          F1
                        </th>
                        <th scope="col" className="text-right">
                          Support
                        </th>
                      </tr>
                    </thead>

                    <tbody>
                      {Object.entries(
                        evaluation.per_class ?? {}
                      ).map(([label, stats]) => (
                        <tr key={label}>
                          <td className="font-semibold text-ink">
                            {label}
                          </td>

                          <td className="num">
                            {stats.precision.toFixed(2)}
                          </td>

                          <td className="num">
                            {stats.recall.toFixed(2)}
                          </td>

                          <td className="num">
                            {stats.f1.toFixed(2)}
                          </td>

                          <td className="num">
                            {stats.support}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>

              <div className="panel mt-4">
                <p className="micro-label">
                  Inference speed
                </p>

                <p className="mt-1.5 text-[0.8125rem] leading-relaxed text-ink-soft">
                  {evaluation.inference_ms_per_ticket} ms per
                  ticket on {evaluation.device} over{' '}
                  {evaluation.inference_seconds_total}s total
                  &mdash; comfortably inside the SRS three-second
                  budget.
                </p>
              </div>

              {evaluation.macro_f1 === 1 && (
                <div className="mt-4">
                  <Alert
                    tone="warning"
                    title="About these metrics"
                  >
                    Perfect scores are expected here: the synthetic
                    training corpus is generated from per-category
                    keyword templates, so the classes are highly
                    separable. The honest claim is that the pipeline
                    works end to end on this data, not that
                    DistilBERT would score 100% on real production
                    tickets.
                  </Alert>
                </div>
              )}
            </>
          ) : (
            <p className="text-sm text-ink-muted">
              No{' '}
              <code className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-xs">
                evaluation_report.json
              </code>{' '}
              was found next to the checkpoint.
            </p>
          )}
        </Card>
      </div>


      {/* Browser ML telemetry analytics */}
      <div className="mt-8">
        <PageHeader
          eyebrow="Live inference data"
          title="Browser ML telemetry"
          description="Aggregated prediction events recorded by employee browsers and stored in PostgreSQL."
          actions={
            <div className="flex flex-wrap items-center gap-2">
              <div className="flex max-w-full flex-wrap rounded-xl border border-line bg-surface p-1" aria-label="Telemetry date range">
                {[
                  { value: '7d', label: '7 days' },
                  { value: '30d', label: '30 days' },
                  { value: 'all', label: 'All time' },
                ].map((option) => (
                  <button
                    key={option.value}
                    type="button"
                    className={`min-h-11 rounded-lg px-3 py-2 text-xs font-semibold transition sm:min-h-0 ${
                      period === option.value
                        ? 'bg-brand-600 text-white shadow-sm'
                        : 'text-ink-soft hover:bg-slate-100 hover:text-ink'
                    }`}
                    aria-pressed={period === option.value}
                    onClick={() => setPeriod(option.value)}
                  >
                    {option.label}
                  </button>
                ))}
              </div>
              <button
                type="button"
                className="btn-secondary"
                onClick={reloadTelemetry}
                disabled={telemetryLoading}
              >
                <RefreshIcon className="h-4 w-4" />
                {telemetryLoading ? 'Refreshing…' : 'Refresh telemetry'}
              </button>
            </div>
          }
        />

        {telemetryError ? (
          <div className="mt-4">
            <Alert tone="warning" title="Telemetry could not be loaded">
              {String(telemetryError.message ?? telemetryError)}
              {' '}Use Refresh telemetry to try again.
            </Alert>
          </div>
        ) : (
          <>
            <div className="mt-4 grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
              <StatCard
                label="Browser predictions"
                value={telemetrySummary.total_predictions ?? 0}
                tone="brand"
                hint={`${telemetrySummary.total_events ?? 0} total telemetry events`}
                icon={ActivityIcon}
              />
              <StatCard
                label="Average confidence"
                value={
                  telemetrySummary.average_confidence == null
                    ? '—'
                    : formatPercent(telemetrySummary.average_confidence * 100)
                }
                hint="Mean confidence of recorded predictions"
                icon={TargetIcon}
              />
              <StatCard
                label="Average inference time"
                value={
                  telemetrySummary.average_inference_ms == null
                    ? '—'
                    : `${Number(telemetrySummary.average_inference_ms).toFixed(1)} ms`
                }
                hint="Browser ONNX inference duration"
                icon={CpuIcon}
              />
              <StatCard
                label="Prediction errors"
                value={telemetrySummary.prediction_errors ?? 0}
                tone={(telemetrySummary.prediction_errors ?? 0) > 0 ? 'warning' : 'success'}
                hint={`${telemetrySummary.model_load_failures ?? 0} model-load failures`}
                icon={AlertTriangleIcon}
              />
            </div>

            <div className="mt-6 grid gap-6 xl:grid-cols-2">
              <Card
                title="Daily prediction activity"
                subtitle="Browser predictions recorded per day"
                icon={ActivityIcon}
              >
                {dailyTrends.length > 0 ? (
                  <DailyBarChart
                    data={dailyTrends}
                    valueKey="prediction_count"
                    valueLabel="Predictions"
                    colorClass="bg-brand-600"
                  />
                ) : (
                  <p className="py-6 text-sm text-ink-muted">
                    No daily prediction data is available for this period.
                  </p>
                )}
              </Card>

              <Card
                title="Inference performance trend"
                subtitle="Average confidence and browser inference duration by day"
                icon={TargetIcon}
              >
                {dailyTrends.length > 0 ? (
                  <div className="space-y-5">
                    <DailyLineChart
                      data={dailyTrends}
                      valueKey="average_confidence"
                      label="Average confidence"
                      formatValue={(value) => `${(value * 100).toFixed(1)}%`}
                      maxValue={1}
                      color="#0d9488"
                    />
                    <DailyLineChart
                      data={dailyTrends}
                      valueKey="average_inference_ms"
                      label="Average inference time"
                      formatValue={(value) => `${value.toFixed(1)} ms`}
                      color="#4f46e5"
                    />
                  </div>
                ) : (
                  <p className="py-6 text-sm text-ink-muted">
                    No daily performance data is available for this period.
                  </p>
                )}
              </Card>
            </div>

            <div className="mt-6">
              <Card
                title="Daily category distribution"
                subtitle="How ticket categories contribute to daily browser predictions"
                icon={LayersIcon}
              >
                {dailyCategoryDistribution.length > 0 ? (
                  <DailyCategoryChart data={dailyCategoryDistribution} />
                ) : (
                  <p className="py-6 text-sm text-ink-muted">
                    No daily category data is available for this period.
                  </p>
                )}
              </Card>
            </div>

            <div className="mt-6 grid gap-6 lg:grid-cols-2">
              <Card
                title="Predictions by category"
                subtitle="Distribution of recorded browser predictions"
                icon={LayersIcon}
              >
                {categoryDistribution.length > 0 ? (
                  <div className="space-y-4">
                    {categoryDistribution.map((item) => {
                      const count = Number(item.count) || 0
                      const percentage = (count / maxCategoryCount) * 100
                      return (
                        <div key={item.category}>
                          <div className="mb-1.5 flex items-center justify-between gap-3 text-sm">
                            <span className="font-medium text-ink">{item.category}</span>
                            <span className="num text-ink-soft">{count}</span>
                          </div>
                          <div
                            className="h-2.5 overflow-hidden rounded-full bg-slate-100"
                            role="img"
                            aria-label={`${item.category}: ${count} predictions`}
                          >
                            <div
                              className="h-full rounded-full bg-brand-600 transition-all"
                              style={{ width: `${percentage}%` }}
                            />
                          </div>
                        </div>
                      )
                    })}
                  </div>
                ) : (
                  <p className="py-6 text-sm text-ink-muted">
                    No browser predictions have been recorded yet.
                  </p>
                )}
              </Card>

              <Card
                title="Telemetry event summary"
                subtitle="Recorded model and inference lifecycle events"
                icon={DatabaseIcon}
              >
                <DetailList>
                  <KeyValue label="Total events">
                    {telemetrySummary.total_events ?? 0}
                  </KeyValue>
                  <KeyValue label="Predictions">
                    {eventCounts.prediction ?? 0}
                  </KeyValue>
                  <KeyValue label="Model-load successes">
                    {eventCounts.model_load_success ?? 0}
                  </KeyValue>
                  <KeyValue label="Model-load failures">
                    {eventCounts.model_load_failure ?? 0}
                  </KeyValue>
                  <KeyValue label="Prediction errors">
                    {eventCounts.prediction_error ?? 0}
                  </KeyValue>
                  <KeyValue label="Users with telemetry">
                    {telemetrySummary.active_users ?? 0}
                  </KeyValue>
                </DetailList>
                <div className="panel mt-4">
                  <p className="text-sm leading-relaxed text-ink-soft">
                    These values describe events received from browsers. They are
                    operational telemetry, not held-out model accuracy or F1 scores.
                  </p>
                </div>
              </Card>
            </div>

            <div className="mt-6">
              <Card
                title="Recent browser ML activity"
                subtitle="Latest 20 telemetry events stored in PostgreSQL"
                icon={ActivityIcon}
                bodyClass="p-0"
              >
                {recentEvents.length > 0 ? (
                  <div className="overflow-x-auto">
                    <table className="table min-w-[760px]">
                      <thead>
                        <tr>
                          <th scope="col">Event</th>
                          <th scope="col">Category</th>
                          <th scope="col" className="text-right">Confidence</th>
                          <th scope="col" className="text-right">Inference</th>
                          <th scope="col">Runtime</th>
                          <th scope="col">Recorded at</th>
                        </tr>
                      </thead>
                      <tbody>
                        {recentEvents.map((event) => (
                          <tr key={event.event_id ?? event.id}>
                            <td>
                              <span className="font-semibold text-ink">
                                {String(event.event_type ?? '—').replaceAll('_', ' ')}
                              </span>
                              {event.error_code ? (
                                <span className="mt-1 block text-xs text-rose-600">
                                  {event.error_code}
                                </span>
                              ) : null}
                            </td>
                            <td>{event.category ?? '—'}</td>
                            <td className="num text-right">
                              {event.confidence == null
                                ? '—'
                                : formatPercent(event.confidence * 100)}
                            </td>
                            <td className="num text-right">
                              {event.inference_ms == null
                                ? '—'
                                : `${Number(event.inference_ms).toFixed(1)} ms`}
                            </td>
                            <td className="text-xs text-ink-soft">
                              {event.execution_provider ?? event.runtime ?? '—'}
                            </td>
                            <td className="text-xs text-ink-soft">
                              {event.created_at
                                ? new Date(event.created_at).toLocaleString()
                                : '—'}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                ) : (
                  <p className="p-5 text-sm text-ink-muted">
                    No telemetry events are available yet.
                  </p>
                )}
              </Card>
            </div>
          </>
        )}
      </div>

      {/* Routing table and training history */}
      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <Card
          title="Routing table"
          subtitle="Category to support team, from the routing engine"
          icon={LayersIcon}
          bodyClass="p-0"
        >
          <DataTable
            columns={[
              {
                key: 'category',
                header: 'Category',
                cellClassName: 'font-semibold text-ink',
                render: ([category]) => category,
              },
              {
                key: 'team',
                header: 'Team',
                render: ([, team]) => team,
              },
            ]}
            rows={Object.entries(routing)}
            rowKey={([category]) => category}
            dense
          />
        </Card>

        <Card
          title="Training history"
          subtitle="Read from training_history.json when present"
          icon={FileTextIcon}
        >
          {training ? (
            <pre className="max-h-80 overflow-auto rounded-xl bg-slate-900 p-4 font-mono text-xs leading-relaxed text-slate-100">
              {JSON.stringify(training, null, 2)}
            </pre>
          ) : (
            <div className="flex flex-col items-center gap-2 py-6 text-center">
              <AlertTriangleIcon className="h-6 w-6 text-ink-faint" />

              <p className="text-sm text-ink-muted">
                No training history file was saved with this
                checkpoint.
              </p>
            </div>
          )}
        </Card>
      </div>

      <p className="mt-6 text-xs text-ink-muted">
        Re-run the pipeline on any ticket from{' '}
        <Link
          to="/admin/tickets"
          className="-my-2 inline-flex min-h-11 items-center gap-1 py-2 font-semibold text-brand-700 hover:underline"
        >
          All tickets
          <ArrowRightIcon className="h-3 w-3" />
        </Link>{' '}
        to verify the stored category and classification source.
      </p>
    </>
  )
}

/** Headline metric tile used inside the evaluation card. */
function Metric({ label, value, raw, tone = 'brand' }) {
  const accents = {
    brand: 'border-brand-200 bg-brand-50/60 text-brand-800',
    accent: 'border-accent-200 bg-accent-50/60 text-accent-800',
    warning: 'border-amber-200 bg-amber-50/60 text-amber-800',
  }

  return (
    <div
      className={`rounded-xl border p-3.5 ${
        accents[tone] ?? accents.brand
      }`}
    >
      <p className="text-[0.6875rem] font-semibold uppercase tracking-[0.06em] opacity-80">
        {label}
      </p>

      <p className="mt-1 text-xl font-semibold leading-none tracking-tight tabular-nums">
        {raw !== undefined ? raw : formatPercent(value)}
      </p>
    </div>
  )
}

/** Compact daily bar chart without an additional charting dependency. */
function DailyBarChart({ data, valueKey, valueLabel, colorClass }) {
  const maxValue = Math.max(1, ...data.map((item) => Number(item[valueKey]) || 0))
  const rows = data.slice(-14)

  return (
    <div className="space-y-3">
      {rows.map((item) => {
        const value = Number(item[valueKey]) || 0
        const width = (value / maxValue) * 100
        return (
          <div
            key={item.date}
            className="grid grid-cols-[3.5rem_minmax(0,1fr)_2rem] items-center gap-2 sm:grid-cols-[5.5rem_minmax(0,1fr)_2.5rem] sm:gap-3"
          >
            <span className="text-xs text-ink-muted">{formatDateLabel(item.date)}</span>
            <div
              className="h-3 overflow-hidden rounded-full bg-slate-100"
              role="img"
              aria-label={`${valueLabel}: ${value} on ${item.date}`}
            >
              <div
                className={`h-full rounded-full ${colorClass} transition-all`}
                style={{ width: `${width}%` }}
              />
            </div>
            <span className="num text-right text-xs font-semibold text-ink">{value}</span>
          </div>
        )
      })}
    </div>
  )
}

/** Small SVG trend line; values remain labelled in the adjacent data rows. */
function DailyLineChart({ data, valueKey, label, formatValue, maxValue, color }) {
  const rows = data.slice(-14)
  const values = rows.map((item) => Number(item[valueKey])).filter(Number.isFinite)
  if (values.length === 0) {
    return <p className="text-sm text-ink-muted">No {label.toLowerCase()} values recorded.</p>
  }

  const ceiling = maxValue ?? Math.max(1, ...values) * 1.15
  const points = rows.map((item, index) => {
    const value = Number(item[valueKey]) || 0
    const x = rows.length === 1 ? 50 : 4 + (index / (rows.length - 1)) * 92
    const y = 38 - (Math.max(0, Math.min(value, ceiling)) / ceiling) * 32
    return { x, y, value, date: item.date }
  })
  const path = points.map((point, index) => `${index === 0 ? 'M' : 'L'} ${point.x} ${point.y}`).join(' ')

  return (
    <div>
      <div className="mb-2 flex items-center justify-between gap-3">
        <p className="text-sm font-semibold text-ink">{label}</p>
        <span className="text-xs text-ink-muted">{formatValue(values[values.length - 1])} latest</span>
      </div>
      <svg viewBox="0 0 100 44" className="h-24 w-full overflow-visible" role="img" aria-label={`${label} trend`}>
        {[6, 22, 38].map((y) => (
          <line key={y} x1="2" x2="98" y1={y} y2={y} stroke="#e2e8f0" strokeDasharray="2 2" />
        ))}
        <path d={path} fill="none" stroke={color} strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
        {points.map((point) => (
          <circle key={point.date} cx={point.x} cy={point.y} r="1.8" fill={color}>
            <title>{`${point.date}: ${formatValue(point.value)}`}</title>
          </circle>
        ))}
      </svg>
      <div className="mt-1 flex justify-between text-[0.6875rem] text-ink-muted">
        <span>{formatDateLabel(rows[0].date)}</span>
        <span>{formatDateLabel(rows[rows.length - 1].date)}</span>
      </div>
    </div>
  )
}

/** Stacked horizontal bars showing each category's share by day. */
function DailyCategoryChart({ data }) {
  const dates = [...new Set(data.map((item) => item.date))].slice(-14)
  const categories = [...new Set(data.map((item) => item.category))]
  const colors = [
    'bg-brand-600',
    'bg-indigo-500',
    'bg-teal-500',
    'bg-amber-500',
    'bg-rose-500',
    'bg-sky-500',
  ]
  const lookup = new Map(data.map((item) => [`${item.date}|${item.category}`, Number(item.count) || 0]))

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-x-4 gap-y-2">
        {categories.map((category, index) => (
          <span key={category} className="inline-flex items-center gap-2 text-xs text-ink-soft">
            <span className={`h-2.5 w-2.5 rounded-sm ${colors[index % colors.length]}`} />
            {category}
          </span>
        ))}
      </div>
      {dates.map((date) => {
        const total = categories.reduce((sum, category) => sum + (lookup.get(`${date}|${category}`) || 0), 0)
        return (
          <div
            key={date}
            className="grid grid-cols-[3.5rem_minmax(0,1fr)_2rem] items-center gap-2 sm:grid-cols-[5.5rem_minmax(0,1fr)_2rem] sm:gap-3"
          >
            <span className="text-xs text-ink-muted">{formatDateLabel(date)}</span>
            <div className="flex h-3 overflow-hidden rounded-full bg-slate-100" aria-label={`${date}: ${total} predictions`}>
              {categories.map((category, index) => {
                const count = lookup.get(`${date}|${category}`) || 0
                return count > 0 ? (
                  <div
                    key={category}
                    className={`${colors[index % colors.length]} h-full`}
                    style={{ width: `${total ? (count / total) * 100 : 0}%` }}
                    title={`${category}: ${count}`}
                  />
                ) : null
              })}
            </div>
            <span className="num text-right text-xs font-semibold text-ink">{total}</span>
          </div>
        )
      })}
    </div>
  )
}

function formatDateLabel(value) {
  if (!value) return '—'
  const date = new Date(`${value}T00:00:00`)
  return Number.isNaN(date.getTime())
    ? String(value)
    : date.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })
}
