import { Search, Loader2, ExternalLink, Unlock, Quote, Copy, ChevronDown, ChevronUp, Languages, AlertCircle } from "lucide-react"
import { useCallback, useEffect, useRef, useState } from "react"

/** Tra cứu bài báo khoa học trên nguồn mở bên ngoài (OpenAlex, Crossref, arXiv, Europe PMC…). */

type Paper = {
  title: string
  authors: string[]
  authors_total: number
  year: number | null
  venue: string
  doi: string
  url: string
  oa_url: string
  is_oa: boolean
  citations: number | null
  abstract: string
  type: string
  sources: string[]
}
type SourceStatus = { id: string; label: string; count: number; error: string | null }
type Resp = { query: string; translated: string | null; total: number; results: Paper[]; sources: SourceStatus[]; took_ms: number }

const LABEL: Record<string, string> = {
  openalex: "OpenAlex",
  crossref: "Crossref",
  arxiv: "arXiv",
  europepmc: "Europe PMC",
  semanticscholar: "Semantic Scholar",
}
const PAGE = 20
const EXAMPLES = ["digital transformation banking", "chuyển đổi số ngân hàng", "ESG firm performance", "machine learning credit risk"]

function apa(p: Paper): string {
  const names = p.authors.slice(0, 20)
  const au = names.length ? names.join(", ") + (p.authors_total > names.length ? ", et al." : "") : ""
  return [au && `${au}.`, `(${p.year ?? "n.d."}).`, `${p.title}.`, p.venue && `${p.venue}.`, p.doi ? `https://doi.org/${p.doi}` : p.url]
    .filter(Boolean)
    .join(" ")
}

export default function ExternalSearch({ api, initialQuery }: { api: string; initialQuery?: string }) {
  const [query, setQuery] = useState(initialQuery || "")
  const [yearFrom, setYearFrom] = useState("")
  const [yearTo, setYearTo] = useState("")
  const [oaOnly, setOaOnly] = useState(false)
  const [sort, setSort] = useState<"relevance" | "year" | "citations">("relevance")
  const [data, setData] = useState<Resp | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [shown, setShown] = useState(PAGE)
  const [open, setOpen] = useState<Record<number, boolean>>({})
  const [copied, setCopied] = useState<number | null>(null)
  const reqId = useRef(0)

  const run = useCallback(
    (q: string, s = sort) => {
      const term = q.trim()
      if (term.length < 2) return
      const id = ++reqId.current
      setLoading(true)
      setError(null)
      fetch(api + "/external/search", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          q: term,
          year_from: yearFrom ? Number(yearFrom) : null,
          year_to: yearTo ? Number(yearTo) : null,
          oa_only: oaOnly,
          sort: s,
          limit: 25,
        }),
      })
        .then(async (r) => {
          if (!r.ok) {
            const d = (await r.json().catch(() => ({}))) as { detail?: string }
            throw new Error(d.detail || `Lỗi ${r.status}`)
          }
          return r.json() as Promise<Resp>
        })
        .then((d) => {
          if (id !== reqId.current) return
          setData(d)
          setShown(PAGE)
          setOpen({})
        })
        .catch((e) => {
          if (id !== reqId.current) return
          setError(e.message || "Không tìm được")
          setData(null)
        })
        .finally(() => id === reqId.current && setLoading(false))
    },
    [api, yearFrom, yearTo, oaOnly, sort]
  )

  useEffect(() => {
    if (initialQuery && initialQuery.trim().length >= 2) run(initialQuery)
    // chỉ chạy khi chuyển sang tab với từ khoá có sẵn
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const results = data?.results ?? []
  const inputCls =
    "h-9 rounded-lg border border-stone-200 dark:border-stone-600 bg-white dark:bg-stone-800 px-2.5 text-sm text-stone-700 dark:text-stone-200 outline-none focus:border-brand focus:ring-2 focus:ring-brand/20"

  return (
    <div>
      <div className="rounded-2xl border border-stone-200 dark:border-stone-700 bg-white dark:bg-stone-800 p-4 shadow-sm sm:p-5">
        <form
          className="relative"
          onSubmit={(e) => {
            e.preventDefault()
            run(query)
          }}
        >
          <Search className="pointer-events-none absolute left-3.5 top-1/2 h-5 w-5 -translate-y-1/2 text-stone-400" />
          <input
            type="text"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder="Chủ đề, từ khoá, tên bài báo… (tiếng Việt hoặc tiếng Anh) rồi nhấn Enter"
            className="h-12 w-full rounded-xl border border-stone-200 dark:border-stone-600 bg-stone-50 dark:bg-stone-800 pl-10 pr-24 text-base text-stone-800 dark:text-stone-200 placeholder:text-stone-400 outline-none transition-colors focus:border-brand focus:bg-white dark:focus:bg-stone-800 focus:ring-2 focus:ring-brand/20"
            autoFocus
          />
          <button
            type="submit"
            disabled={loading || query.trim().length < 2}
            className="absolute right-1.5 top-1/2 inline-flex h-9 -translate-y-1/2 items-center gap-1.5 rounded-lg bg-brand px-3.5 text-sm font-medium text-white hover:opacity-90 disabled:opacity-50"
          >
            {loading ? <Loader2 className="h-4 w-4 animate-spin" /> : <Search className="h-4 w-4" />} Tìm
          </button>
        </form>
        <div className="mt-3 flex flex-wrap items-center gap-2 text-sm">
          <label className="flex items-center gap-1.5 text-stone-500">
            Năm từ
            <input inputMode="numeric" maxLength={4} value={yearFrom} onChange={(e) => setYearFrom(e.target.value.replace(/\D/g, ""))} placeholder="2018" className={`${inputCls} w-20`} />
          </label>
          <label className="flex items-center gap-1.5 text-stone-500">
            đến
            <input inputMode="numeric" maxLength={4} value={yearTo} onChange={(e) => setYearTo(e.target.value.replace(/\D/g, ""))} placeholder="2026" className={`${inputCls} w-20`} />
          </label>
          <label className="ml-1 flex cursor-pointer items-center gap-1.5 text-stone-600 dark:text-stone-300">
            <input type="checkbox" checked={oaOnly} onChange={(e) => setOaOnly(e.target.checked)} className="h-4 w-4 accent-[#0061bb]" />
            Chỉ bài đọc miễn phí
          </label>
          <select
            value={sort}
            onChange={(e) => {
              const s = e.target.value as typeof sort
              setSort(s)
              if (data) run(query, s)
            }}
            className={`${inputCls} ml-auto`}
            aria-label="Sắp xếp"
          >
            <option value="relevance">Liên quan nhất</option>
            <option value="year">Mới nhất</option>
            <option value="citations">Nhiều trích dẫn</option>
          </select>
        </div>
        {!data && !loading && (
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <span className="text-xs text-stone-500">Thử</span>
            {EXAMPLES.map((s) => (
              <button
                key={s}
                type="button"
                onClick={() => {
                  setQuery(s)
                  run(s)
                }}
                className="rounded-lg bg-stone-100 dark:bg-stone-700 px-2.5 py-1.5 text-xs font-medium text-stone-600 dark:text-stone-300 hover:bg-brand/10 hover:text-brand"
              >
                {s}
              </button>
            ))}
          </div>
        )}
      </div>

      {error && (
        <div className="mt-4 flex items-start gap-2 rounded-xl border border-amber-200 dark:border-amber-800 bg-amber-50 dark:bg-amber-900/30 px-4 py-3 text-sm text-amber-800 dark:text-amber-200">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" /> {error}
        </div>
      )}

      {!data && !loading && !error && (
        <p className="py-10 text-center text-sm text-stone-400">
          Tìm bài báo khoa học trên các nguồn mở quốc tế: OpenAlex, Crossref, arXiv, Europe PMC. Câu hỏi tiếng Việt được tự chuyển sang từ khoá tiếng Anh.
        </p>
      )}

      {loading && !data && (
        <p className="flex items-center justify-center gap-2 py-10 text-sm text-stone-500">
          <Loader2 className="h-4 w-4 animate-spin" /> Đang tìm trên các nguồn bên ngoài, thường mất 3–10 giây…
        </p>
      )}

      {data && (
        <section className={`mt-5 ${loading ? "opacity-60" : ""}`}>
          <div className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-1.5">
            <h2 className="text-base font-semibold text-stone-700 dark:text-stone-200">
              {data.total.toLocaleString("vi")} bài báo cho &quot;{data.query}&quot;
            </h2>
            {data.translated && (
              <span className="inline-flex items-center gap-1 rounded-md bg-stone-100 dark:bg-stone-700 px-2 py-0.5 text-xs text-stone-600 dark:text-stone-300" title="Truy vấn tiếng Việt đã được chuyển sang từ khoá tiếng Anh để tìm trên nguồn quốc tế">
                <Languages className="h-3.5 w-3.5" /> Đã tìm bằng: {data.translated}
              </span>
            )}
          </div>
          <div className="mb-4 flex flex-wrap gap-1.5 text-xs">
            {data.sources.map((s) => (
              <span
                key={s.id}
                title={s.error ? `${s.label}: ${s.error}` : undefined}
                className={`rounded-md px-2 py-0.5 ring-1 ${s.error ? "bg-stone-50 dark:bg-stone-800 text-stone-400 ring-stone-200 dark:ring-stone-700 line-through" : "bg-brand/5 text-brand ring-brand/20"}`}
              >
                {s.label} {s.error ? "" : s.count}
              </span>
            ))}
          </div>

          {results.length === 0 && (
            <div className="rounded-xl border border-stone-200 dark:border-stone-700 bg-stone-50 dark:bg-stone-800/50 py-14 text-center text-sm text-stone-500 dark:text-stone-400">
              Không tìm thấy bài báo phù hợp. Thử từ khoá tiếng Anh, bỏ bớt bộ lọc năm hoặc bỏ «Chỉ bài đọc miễn phí».
            </div>
          )}

          <div className="space-y-3">
            {results.slice(0, shown).map((p, i) => {
              const link = p.doi ? `https://doi.org/${p.doi}` : p.url
              const expanded = !!open[i]
              return (
                <article key={i} className="rounded-xl border border-stone-200 dark:border-stone-700 bg-white dark:bg-stone-800 p-4 shadow-sm">
                  <h3 className="text-[15px] font-semibold leading-snug text-stone-800 dark:text-stone-100">
                    {link ? (
                      <a href={link} target="_blank" rel="noopener noreferrer" className="hover:text-brand hover:underline">
                        {p.title}
                      </a>
                    ) : (
                      p.title
                    )}
                  </h3>
                  <p className="mt-1 text-sm text-stone-600 dark:text-stone-300">
                    {p.authors.slice(0, 6).join(", ")}
                    {p.authors_total > 6 ? ` và ${p.authors_total - 6} tác giả khác` : ""}
                  </p>
                  <p className="mt-0.5 text-sm text-stone-500 dark:text-stone-400">
                    {[p.year, p.venue].filter(Boolean).join(" · ")}
                    {p.citations != null && p.citations > 0 && (
                      <span className="ml-2 inline-flex items-center gap-1"><Quote className="h-3 w-3" />{p.citations.toLocaleString("vi")} trích dẫn</span>
                    )}
                  </p>
                  {p.abstract && (
                    <div className="mt-2 text-sm text-stone-600 dark:text-stone-300">
                      <p className={expanded ? "" : "line-clamp-2"}>{p.abstract}</p>
                      <button type="button" onClick={() => setOpen((o) => ({ ...o, [i]: !expanded }))} className="mt-1 inline-flex items-center gap-0.5 text-xs font-medium text-brand">
                        {expanded ? <>Thu gọn <ChevronUp className="h-3.5 w-3.5" /></> : <>Xem tóm tắt <ChevronDown className="h-3.5 w-3.5" /></>}
                      </button>
                    </div>
                  )}
                  <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
                    {p.oa_url ? (
                      <a href={p.oa_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 rounded-lg bg-emerald-50 dark:bg-emerald-900/30 px-2.5 py-1 font-medium text-emerald-700 dark:text-emerald-300 ring-1 ring-emerald-200 dark:ring-emerald-800 hover:bg-emerald-100">
                        <Unlock className="h-3.5 w-3.5" /> Đọc miễn phí
                      </a>
                    ) : p.is_oa ? (
                      <span className="inline-flex items-center gap-1 rounded-lg bg-emerald-50 dark:bg-emerald-900/30 px-2.5 py-1 text-emerald-700 dark:text-emerald-300 ring-1 ring-emerald-200 dark:ring-emerald-800"><Unlock className="h-3.5 w-3.5" /> Truy cập mở</span>
                    ) : null}
                    {link && (
                      <a href={link} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 rounded-lg border border-stone-200 dark:border-stone-600 px-2.5 py-1 font-medium text-stone-600 dark:text-stone-300 hover:bg-stone-50 dark:hover:bg-stone-700">
                        <ExternalLink className="h-3.5 w-3.5" /> {p.doi ? "DOI" : "Trang bài báo"}
                      </a>
                    )}
                    <button
                      type="button"
                      onClick={() => {
                        navigator.clipboard.writeText(apa(p)).then(() => {
                          setCopied(i)
                          setTimeout(() => setCopied(null), 1500)
                        })
                      }}
                      className="inline-flex items-center gap-1 rounded-lg border border-stone-200 dark:border-stone-600 px-2.5 py-1 font-medium text-stone-600 dark:text-stone-300 hover:bg-stone-50 dark:hover:bg-stone-700"
                    >
                      <Copy className="h-3.5 w-3.5" /> {copied === i ? "Đã chép" : "Trích dẫn APA"}
                    </button>
                    <span className="ml-auto text-stone-400">Nguồn: {p.sources.map((s) => LABEL[s] || s).join(", ")}</span>
                  </div>
                </article>
              )
            })}
          </div>

          {results.length > shown && (
            <div className="mt-5 text-center">
              <button type="button" onClick={() => setShown((n) => n + PAGE)} className="rounded-xl bg-brand px-5 py-2.5 text-sm font-medium text-white shadow-sm hover:opacity-90">
                Xem thêm ({results.length - shown})
              </button>
            </div>
          )}
          <p className="mt-6 text-center text-xs text-stone-400">
            Kết quả lấy trực tiếp từ nguồn mở quốc tế, không phải tài liệu thư viện đang có. Bài có nhãn «Đọc miễn phí» mở được ngay; bài khác có thể cần truy cập qua CSDL thư viện đã mua.
          </p>
        </section>
      )}
    </div>
  )
}
