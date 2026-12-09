import { Search, Loader2, ExternalLink, Unlock, FileDown, BookOpen, Languages, AlertCircle, Copy, LogIn } from "lucide-react"
import { useCallback, useEffect, useRef, useState } from "react"

/** Tra cứu học liệu mở bên ngoài: giáo trình, sách, chương sách đọc miễn phí (OpenStax, Open Library, OpenAlex). */

type Book = {
  title: string
  subtitle: string
  authors: string[]
  authors_total: number
  year: number | null
  publisher: string
  kind: "textbook" | "book" | "chapter"
  kind_label: string
  license: string
  access: "open" | "borrow"
  read_url: string
  pdf_url: string
  doi: string
  isbn: string[]
  cover: string
  language: string
  subjects: string[]
  sources: string[]
}
type SourceStatus = { id: string; label: string; count: number; error: string | null }
type Resp = {
  query: string
  topic: string
  translated: string | null
  textbook: boolean
  total: number
  results: Book[]
  sources: SourceStatus[]
  took_ms: number
}

const LABEL: Record<string, string> = { openstax: "OpenStax", openlibrary: "Open Library", openalex: "OpenAlex" }
const PAGE = 20
const EXAMPLES = ["giáo trình kinh tế vi mô", "nguyên lý kế toán", "machine learning textbook", "marketing"]

const KIND_CLS: Record<string, string> = {
  textbook: "bg-brand/10 text-brand ring-brand/20",
  book: "bg-stone-100 dark:bg-stone-700 text-stone-600 dark:text-stone-300 ring-stone-200 dark:ring-stone-600",
  chapter: "bg-amber-50 dark:bg-amber-900/30 text-amber-700 dark:text-amber-300 ring-amber-200 dark:ring-amber-800",
}

function apa(b: Book): string {
  const names = b.authors.slice(0, 20)
  const au = names.length ? names.join(", ") + (b.authors_total > names.length ? ", et al." : "") : ""
  return [au && `${au}.`, `(${b.year ?? "n.d."}).`, `${b.title}.`, b.publisher && `${b.publisher}.`, b.doi ? `https://doi.org/${b.doi}` : b.read_url]
    .filter(Boolean)
    .join(" ")
}

export default function OerSearch({ api, initialQuery }: { api: string; initialQuery?: string }) {
  const [query, setQuery] = useState(initialQuery || "")
  const [yearFrom, setYearFrom] = useState("")
  const [yearTo, setYearTo] = useState("")
  const [pdfOnly, setPdfOnly] = useState(false)
  const [sort, setSort] = useState<"relevance" | "year">("relevance")
  const [data, setData] = useState<Resp | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [shown, setShown] = useState(PAGE)
  const [copied, setCopied] = useState<number | null>(null)
  const reqId = useRef(0)

  const run = useCallback(
    (q: string, s = sort) => {
      const term = q.trim()
      if (term.length < 2) return
      const id = ++reqId.current
      setLoading(true)
      setError(null)
      fetch(api + "/oer/search", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          q: term,
          year_from: yearFrom ? Number(yearFrom) : null,
          year_to: yearTo ? Number(yearTo) : null,
          pdf_only: pdfOnly,
          sort: s,
          limit: 30,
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
        })
        .catch((e) => {
          if (id !== reqId.current) return
          setError(e.message || "Không tìm được")
          setData(null)
        })
        .finally(() => id === reqId.current && setLoading(false))
    },
    [api, yearFrom, yearTo, pdfOnly, sort]
  )

  useEffect(() => {
    if (initialQuery && initialQuery.trim().length >= 2) run(initialQuery)
    // chỉ chạy khi chuyển sang tab với từ khoá có sẵn
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  const results = data?.results ?? []
  const inputCls =
    "h-9 rounded-lg border border-stone-200 dark:border-stone-600 bg-white dark:bg-stone-800 px-2.5 text-sm text-stone-700 dark:text-stone-200 outline-none focus:border-brand focus:ring-2 focus:ring-brand/20"
  const btnCls =
    "inline-flex items-center gap-1 rounded-lg border border-stone-200 dark:border-stone-600 px-2.5 py-1 font-medium text-stone-600 dark:text-stone-300 hover:bg-stone-50 dark:hover:bg-stone-700"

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
            placeholder="Tên môn học, chủ đề, tên sách… (tiếng Việt hoặc tiếng Anh) rồi nhấn Enter"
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
            <input inputMode="numeric" maxLength={4} value={yearFrom} onChange={(e) => setYearFrom(e.target.value.replace(/\D/g, ""))} placeholder="2015" className={`${inputCls} w-20`} />
          </label>
          <label className="flex items-center gap-1.5 text-stone-500">
            đến
            <input inputMode="numeric" maxLength={4} value={yearTo} onChange={(e) => setYearTo(e.target.value.replace(/\D/g, ""))} placeholder="2026" className={`${inputCls} w-20`} />
          </label>
          <label className="ml-1 flex cursor-pointer items-center gap-1.5 text-stone-600 dark:text-stone-300">
            <input type="checkbox" checked={pdfOnly} onChange={(e) => setPdfOnly(e.target.checked)} className="h-4 w-4 accent-[#0061bb]" />
            Chỉ bản có PDF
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
          Tìm giáo trình và sách đọc miễn phí từ các nguồn mở quốc tế: OpenStax, Open Library, OpenAlex (gồm sách mở của DOAB, OAPEN…). Từ khoá tiếng Việt được tự chuyển sang tiếng Anh.
        </p>
      )}

      {loading && !data && (
        <p className="flex items-center justify-center gap-2 py-10 text-sm text-stone-500">
          <Loader2 className="h-4 w-4 animate-spin" /> Đang tìm học liệu mở, thường mất 2–8 giây…
        </p>
      )}

      {data && (
        <section className={`mt-5 ${loading ? "opacity-60" : ""}`}>
          <div className="mb-3 flex flex-wrap items-center gap-x-3 gap-y-1.5">
            <h2 className="text-base font-semibold text-stone-700 dark:text-stone-200">
              {data.total.toLocaleString("vi")} học liệu cho &quot;{data.query}&quot;
            </h2>
            {data.translated && (
              <span className="inline-flex items-center gap-1 rounded-md bg-stone-100 dark:bg-stone-700 px-2 py-0.5 text-xs text-stone-600 dark:text-stone-300" title="Chủ đề tiếng Việt đã được chuyển sang tiếng Anh để tìm trên nguồn quốc tế">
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
              Không tìm thấy học liệu mở phù hợp. Thử tên môn học bằng tiếng Anh (vd. «microeconomics»), bỏ bớt bộ lọc năm hoặc bỏ «Chỉ bản có PDF».
            </div>
          )}

          <div className="space-y-3">
            {results.slice(0, shown).map((b, i) => (
              <article key={i} className="flex gap-4 rounded-xl border border-stone-200 dark:border-stone-700 bg-white dark:bg-stone-800 p-4 shadow-sm">
                {b.cover ? (
                  <img src={b.cover} alt="" loading="lazy" referrerPolicy="no-referrer" className="hidden h-24 w-16 shrink-0 rounded object-cover ring-1 ring-stone-200 dark:ring-stone-700 sm:block" />
                ) : (
                  <div className="hidden h-24 w-16 shrink-0 items-center justify-center rounded bg-stone-100 dark:bg-stone-700 sm:flex">
                    <BookOpen className="h-6 w-6 text-stone-400" />
                  </div>
                )}
                <div className="min-w-0 flex-1">
                  <div className="flex flex-wrap items-start gap-2">
                    <span className={`mt-0.5 shrink-0 rounded px-1.5 py-0.5 text-[11px] font-medium ring-1 ${KIND_CLS[b.kind] || KIND_CLS.book}`}>{b.kind_label}</span>
                    <h3 className="min-w-0 flex-1 text-[15px] font-semibold leading-snug text-stone-800 dark:text-stone-100">
                      {b.read_url ? (
                        <a href={b.read_url} target="_blank" rel="noopener noreferrer" className="hover:text-brand hover:underline">
                          {b.title}
                        </a>
                      ) : (
                        b.title
                      )}
                    </h3>
                  </div>
                  {b.subtitle && <p className="mt-0.5 text-sm text-stone-500 dark:text-stone-400">{b.kind === "chapter" ? `Trong: ${b.subtitle}` : b.subtitle}</p>}
                  {b.authors.length > 0 && (
                    <p className="mt-1 text-sm text-stone-600 dark:text-stone-300">
                      {b.authors.slice(0, 5).join(", ")}
                      {b.authors_total > 5 ? ` và ${b.authors_total - 5} tác giả khác` : ""}
                    </p>
                  )}
                  <p className="mt-0.5 text-sm text-stone-500 dark:text-stone-400">
                    {[b.year, b.publisher, b.license && `Giấy phép: ${b.license}`].filter(Boolean).join(" · ")}
                  </p>
                  <div className="mt-3 flex flex-wrap items-center gap-2 text-xs">
                    {b.pdf_url && (
                      <a href={b.pdf_url} target="_blank" rel="noopener noreferrer" className="inline-flex items-center gap-1 rounded-lg bg-emerald-50 dark:bg-emerald-900/30 px-2.5 py-1 font-medium text-emerald-700 dark:text-emerald-300 ring-1 ring-emerald-200 dark:ring-emerald-800 hover:bg-emerald-100">
                        <FileDown className="h-3.5 w-3.5" /> Tải PDF
                      </a>
                    )}
                    {b.read_url && b.access === "open" && (
                      <a href={b.read_url} target="_blank" rel="noopener noreferrer" className={b.pdf_url ? btnCls : "inline-flex items-center gap-1 rounded-lg bg-emerald-50 dark:bg-emerald-900/30 px-2.5 py-1 font-medium text-emerald-700 dark:text-emerald-300 ring-1 ring-emerald-200 dark:ring-emerald-800 hover:bg-emerald-100"}>
                        <Unlock className="h-3.5 w-3.5" /> Đọc trực tuyến
                      </a>
                    )}
                    {b.read_url && b.access === "borrow" && (
                      <a href={b.read_url} target="_blank" rel="noopener noreferrer" className={btnCls} title="Mượn đọc trực tuyến miễn phí, cần đăng nhập tài khoản Open Library (miễn phí)">
                        <LogIn className="h-3.5 w-3.5" /> Mượn đọc (cần tài khoản)
                      </a>
                    )}
                    {b.doi && (
                      <a href={`https://doi.org/${b.doi}`} target="_blank" rel="noopener noreferrer" className={btnCls}>
                        <ExternalLink className="h-3.5 w-3.5" /> DOI
                      </a>
                    )}
                    <button
                      type="button"
                      onClick={() => {
                        navigator.clipboard.writeText(apa(b)).then(() => {
                          setCopied(i)
                          setTimeout(() => setCopied(null), 1500)
                        })
                      }}
                      className={btnCls}
                    >
                      <Copy className="h-3.5 w-3.5" /> {copied === i ? "Đã chép" : "Trích dẫn APA"}
                    </button>
                    <span className="ml-auto text-stone-400">Nguồn: {b.sources.map((s) => LABEL[s] || s).join(", ")}</span>
                  </div>
                </div>
              </article>
            ))}
          </div>

          {results.length > shown && (
            <div className="mt-5 text-center">
              <button type="button" onClick={() => setShown((n) => n + PAGE)} className="rounded-xl bg-brand px-5 py-2.5 text-sm font-medium text-white shadow-sm hover:opacity-90">
                Xem thêm ({results.length - shown})
              </button>
            </div>
          )}
          <p className="mt-6 text-center text-xs text-stone-400">
            Học liệu lấy trực tiếp từ nguồn mở quốc tế, không phải tài liệu Thư viện đang có. Bản «Tải PDF» và «Đọc trực tuyến» dùng được ngay; bản «Mượn đọc» cần tài khoản Open Library miễn phí. Hãy tôn trọng giấy phép của từng tài liệu.
          </p>
        </section>
      )}
    </div>
  )
}
