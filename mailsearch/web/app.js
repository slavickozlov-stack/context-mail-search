import {icon} from "./icons.js"
import {drawStream} from "./stream.js"

const $ = id => document.getElementById(id)
const pulse = drawStream($("flow"))
const pages = {search: "Поиск по архиву", saved: "Избранное", history: "История поиска"}
const kinds = {all: "Все", mail: "Письма", attachment: "Вложения", document: "Документы"}
const labels = {mail: "Письмо", attachment: "Вложение", document: "Документ"}
const bookmarks = new Map()
const recent = []
const defaults = {sender: "", since: "", until: "", direct: false}
const form = $("filterForm").elements
let page = "search", kind = "all", filters = {...defaults}, query = ""
let token = "", demo = false, info, data, request = 0, toastTimer
let previewId = 0, trail = [], previewText = ""

function element(tag, cls, text) {
  const node = document.createElement(tag)
  if (cls) node.className = cls
  if (text) node.textContent = text
  return node
}

function button(label, cls, action, symbol) {
  const btn = element("button", cls)
  if (symbol) btn.append(icon(symbol))
  if (label) btn.append(label)
  btn.onclick = action
  return btn
}

function toast(message) {
  clearTimeout(toastTimer)
  $("toast").textContent = message
  $("toast").hidden = false
  toastTimer = setTimeout(() => $("toast").hidden = true, 2400)
}

function dateLabel(date) {
  return date ? new Date(date + "T00:00:00").toLocaleDateString("ru-RU",
    {day:"numeric", month:"short", year:"numeric"}).replace(/ г\.$/, "") : ""
}

function highlight(text, term) {
  const fragment = document.createDocumentFragment()
  const words = term.match(/[\p{L}\d-]+/gu)
  if (!words) return document.createTextNode(text)
  const regex = new RegExp("(?<![\\p{L}\\d-])(?:" + words.join("|") + ")(?![\\p{L}\\d-])","giu")
  let from = 0
  for (const match of text.matchAll(regex)) {
    fragment.append(text.slice(from, match.index), element("mark", "", match[0]))
    from = match.index + match[0].length
  }
  fragment.append(text.slice(from))
  return fragment
}

async function api(url, body, signal) {
  let response
  try {
    response = await fetch(url, {
      method: body ? "POST" : "GET", signal, cache: "no-store",
      headers: {
        ...(token && {Authorization: "Bearer " + token}),
        ...(body && {"Content-Type": "application/json"}),
      },
      body: body && JSON.stringify(body),
    })
  } catch (e) {
    if (e.name === "AbortError") throw e
    throw new Error("Сервер недоступен. Проверьте подключение и повторите попытку.")
  }
  if (response.status === 401) {
    lock()
    throw new Error("Проверьте ключ доступа и повторите попытку.")
  }
  if (response.status === 403) throw new Error("Обновление индекса доступно только редактору.")
  if (response.status === 409) throw new Error("Индекс изменился. Повторите поиск.")
  if (response.status === 422) throw new Error("Проверьте запрос и даты в фильтрах.")
  if (response.status === 404) throw new Error("Источник не найден в архиве.")
  if (!response.ok) throw new Error("Ошибка сервера. Попробуйте ещё раз.")
  return response.json()
}

function updateStatus() {
  $("status").textContent = !info ? "Нет подключения" : demo ? "Демо-архив" : "Индекс готов"
  $("status").classList.toggle("ready", !!info)
  $("archive").hidden = !info
  $("login").hidden = !!info
  $("accountTitle").textContent = info ? "Настройки архива" : "Вход в архив"
  if (!info) return
  $("logout").hidden = demo
  $("reindex").hidden = !info.can_reindex
  $("details").replaceChildren(
    element("p", "", demo ? "Демо-архив с вымышленными письмами и документами." : "Архив подключён."),
    element("div", "", "Источников в индексе — " + info.sources),
    element("div", "", "Предупреждений — " + info.warnings),
    element("div", "", "Поиск — " + (info.encoder ? "гибридный, " + info.encoder.toUpperCase() : "лексический и контекстный")),
  )
}

function lock() {
  request++
  token = ""
  info = data = null
  bookmarks.clear()
  recent.length = 0
  $("reader").close()
  $("filterDialog").close()
  $("token").value = ""
  updateStatus()
  render()
  if (!$("account").open) $("account").showModal()
  $("token").focus()
}

async function connect() {
  $("accountNotice").textContent = ""
  try {
    info = await api("/v1/info")
    $("token").value = ""
    updateStatus()
    $("account").close()
    if (demo) {
      $("query").value = "Орион"
      await run(true)
    } else {
      render()
      $("query").focus()
    }
  } catch (error) {
    lock()
    $("accountNotice").textContent = error.message
  }
}

function blank(title, hint, symbol, action, label) {
  const box = element("div", "empty")
  box.append(icon(symbol), element("h2", "", title), element("p", "", hint))
  if (action) box.append(button(label, "secondary", action))
  $("results").replaceChildren(box)
}

function navigate(next) {
  page = next
  document.querySelectorAll("nav button").forEach(btn => {
    if (btn.dataset.page === page) btn.setAttribute("aria-current", "page")
    else btn.removeAttribute("aria-current")
  })
  $("heading").textContent = pages[page]
  $("search").hidden = page !== "search"
  document.querySelector(".cover").classList.toggle("small", page !== "search")
  render()
  window.scrollTo(0,0)
}

function remember(payload) {
  const key = JSON.stringify(payload)
  const pos = recent.findIndex(item => item.key === key)
  if (pos >= 0) recent.splice(pos, 1)
  recent.unshift({key, ...payload})
  if (recent.length > 50) recent.pop()
}

let controller
async function run(record = false, append = false) {
  if (!info) return lock()
  if (record) {
    query = $("query").value.trim()
    kind = "all"
  }
  if (!query) {
    data = null
    render()
    $("query").focus()
    return
  }
  const id = ++request
  controller?.abort()
  controller = new AbortController()
  const old = data
  if (!append) data = null
  $("results").setAttribute("aria-busy","true")
  $("more").disabled = true
  $("notice").textContent = "Ищем в архиве…"
  const payload = {query, ...filters}
  try {
    const next = await api("/v1/search", {
      ...payload, since: filters.since || null, until: filters.until || null,
      kind, order: $("order").value, limit: 20, details: true,
      ...(append && {offset: old.next_offset, snapshot: old.snapshot}),
    }, controller.signal)
    if (request !== id) return
    if (append) next.hits = old.hits.concat(next.hits)
    if (next.snapshot !== info.snapshot) {
      bookmarks.clear()
      info = await api("/v1/info", undefined, controller.signal)
      if (request !== id) return
      updateStatus()
    }
    data = next
    if (page === "search" && !append && next.total) pulse()
    if (record) remember(payload)
    render()
    if (append && page === "search") $("results").children[old.hits.length]?.querySelector("button")?.focus()
  } catch (error) {
    if (id !== request || error.name === "AbortError") return
    data = null
    render()
    if (page === "search") blank("Не удалось выполнить поиск", error.message, "search", () => run(true), "Повторить")
  } finally {
    if (id === request) {
      $("results").removeAttribute("aria-busy")
      $("more").disabled = false
    }
  }
}

function showFilters() {
  const chips = $("chips")
  chips.replaceChildren()
  const text = {
    sender: "От " + filters.sender, direct: "Только прямые совпадения",
    since: "С " + dateLabel(filters.since), until: "По " + dateLabel(filters.until),
  }
  for (const [key, value] of Object.entries(filters)) {
    if (!value) continue
    const chip = button(text[key], "chip", () => {
      filters[key] = defaults[key]
      kind = "all"
      showFilters()
      run()
    })
    chip.append(icon("x"))
    chip.setAttribute("aria-label", "Убрать фильтр «" + text[key] + "»")
    chips.append(chip)
  }
  chips.hidden = page !== "search" || !chips.childElementCount
  $("filters").classList.toggle("active", !!chips.childElementCount)
}

function render() {
  $("results").replaceChildren()
  $("bar").hidden = $("more").hidden = true
  $("notice").textContent = ""
  $("clear").hidden = !$("query").value
  document.querySelector(".cover").classList.toggle("no-match", page === "search" && data?.total === 0)
  $("scope").hidden = !info || page !== "search"
  if (info) {
    const number = n => n.toLocaleString("ru-RU")
    const sources = info.sources % 10 === 1 && info.sources % 100 !== 11 ? "источника" : "источников"
    $("scopeText").textContent = data
      ? "Найдено " + number(data.total) + " из " + number(info.sources) + " " + sources
      : "Источников в архиве — " + number(info.sources)
  }
  showFilters()
  if (!info) {
    blank("Подключите архив", "Для поиска нужен ключ доступа к серверу.", "search", lock, "Ввести ключ")
    return
  }
  if (page === "history") {
    if (!recent.length) return blank("История пока пуста", "Здесь появятся запросы из этой вкладки.", "history")
    const clearHistory = button("Очистить историю", "text", () => { recent.length = 0; render() })
    $("notice").append(clearHistory)
    for (const {query: text, key, ...params} of recent) {
      const row = button("", "recent", () => {
        filters = params
        $("query").value = text
        navigate("search")
        run(true)
      }, "history")
      const lines = element("span")
      lines.append(element("strong", "", text), element("small", "",
        [params.sender, dateLabel(params.since), dateLabel(params.until),
         params.direct && "Только прямые совпадения"].filter(Boolean).join(" · ")))
      row.append(lines, icon("arrow"))
      $("results").append(row)
    }
    return
  }
  if (page === "saved") {
    if (!bookmarks.size) return blank("Нет избранных источников", "Нажмите на закладку в результатах поиска.", "bookmark")
    for (const {hit, term, snapshot} of bookmarks.values()) addRow(hit, term, snapshot)
    return
  }
  if (!data) return blank("Что найти?", "Введите тему письма, фразу, имя отправителя или название файла.", "search")
  $("bar").hidden = false
  $("kinds").replaceChildren()
  for (const [key, label] of Object.entries(kinds)) {
    const tab = button(label, "tab", async () => {
      if (kind === key) return
      kind = key
      await run()
      if (page === "search") $("kinds").querySelector('[aria-pressed="true"]')?.focus({preventScroll:true})
    }, key)
    tab.setAttribute("aria-pressed", String(key === kind))
    tab.append(element("span", "count", String(data.counts[key])))
    $("kinds").append(tab)
  }
  if (data.warnings) $("notice").textContent = "При индексации возникли предупреждения (" + data.warnings + "). Часть данных может отсутствовать."
  if (!data.total) {
    const scoped = kind !== "all" || !$("chips").hidden
    return blank("Ничего не найдено", scoped ? "Попробуйте поискать во всём архиве." : "Попробуйте другое слово или более короткую фразу.",
      "search", scoped ? resetFilters : () => $("query").select(), scoped ? "Сбросить фильтры" : "Изменить запрос")
  }
  for (const hit of data.hits) addRow(hit, query, data.snapshot)
  $("more").hidden = data.next_offset === null
}

function addRow(hit, term, snapshot) {
  const row = element("article", "row")
  const open = button("", "open", () => {
    trail = []
    read(hit.source, snapshot, term, hit)
  })
  const badge = element("span", "badge " + hit.kind)
  badge.append(icon(hit.kind))
  const copy = element("span", "summary")
  const title = element("span", "subject")
  title.append(highlight(hit.title, term))
  const author = hit.sender.replace(/\s*<[^<>]+>$/, "").replace(/^"|"$/g, "")
  const meta = element("span", "meta")
  const parts = [labels[hit.kind], author, dateLabel(hit.date)]
  if (hit.kind === "document") parts[1] = hit.title.split(".").pop().toUpperCase()
  meta.append(parts.filter(Boolean).join("  ·  "))
  const snippet = element("span", "snippet")
  // The subject itself may contain a dash. Skip it before finding the body.
  const prefix = hit.kind === "document" ? hit.title.replace(/\.[^.]+$/, "") : hit.title
  const sep = hit.snippet.indexOf(" — ", hit.snippet.startsWith(prefix) ? prefix.length : 0)
  let body = hit.snippet.slice(sep >= 0 ? sep + 3 : 0)
  if (hit.group === "related" && hit.reason.startsWith("Совпадение")) body = hit.reason
  const at = body.toLowerCase().indexOf(term.toLowerCase())
  if (at > 85) body = "… " + body.slice(at - 43)
  snippet.append(highlight(body, term))
  if (hit.group !== "direct") meta.append(" ", element("span", "reason", hit.group === "context" ? "По смыслу" : "Связано"))
  copy.append(title, meta, snippet)
  open.append(badge, copy)
  const save = button("", "icon save", () => {
    if (bookmarks.has(hit.source)) bookmarks.delete(hit.source)
    else bookmarks.set(hit.source, {hit, term, snapshot})
    update()
    toast(bookmarks.has(hit.source) ? "Добавлено в избранное" : "Удалено из избранного")
    if (page === "saved") render()
  }, "bookmark")
  function update() {
    const active = bookmarks.has(hit.source)
    save.setAttribute("aria-pressed", String(active))
    save.title = active ? "Удалить из избранного" : "Добавить в избранное"
    save.setAttribute("aria-label", save.title + " — " + hit.title)
  }
  update()
  row.append(open, save)
  $("results").append(row)
}

async function read(source, snapshot, term, hit) {
  const id = ++previewId
  const box = $("preview")
  $("copy").disabled = true
  $("back").hidden = !trail.length
  $("readKind").textContent = "Просмотр"
  box.textContent = "Загрузка…"
  if (!$("reader").open) $("reader").showModal()
  try {
    const item = await api("/v1/preview", {source, snapshot})
    if (id !== previewId || !$("reader").open) return
    $("readKind").textContent = labels[item.kind]
    box.replaceChildren()
    const heading = element("h2")
    heading.append(highlight(item.title, term))
    box.append(heading)
    for (const line of [item.sender, item.recipient && "Кому " + item.recipient, dateLabel(item.date)]) {
      if (line) box.append(element("div", "line", line))
    }
    const body = element("div", "body")
    previewText = item.text
    $("copy").disabled = !previewText
    body.append(highlight(previewText || "В источнике нет текстового содержимого.", term))
    box.append(body)
    if (item.truncated) {
      box.append(element("p", "", "Показано начало источника (32 000 символов)."))
      if (hit) box.append(element("p", "", hit.snippet))
    }
    for (const child of [item.parent, ...item.attachments].filter(Boolean)) {
      const parentLabel = child.toLowerCase().endsWith(".eml") ? "Открыть исходное письмо" : "Открыть архив"
      box.append(button(child === item.parent ? parentLabel : child.slice(source.length + 3),
        "link", () => {
          trail.push([source, snapshot, term, hit])
          read(child, snapshot, term)
        }, child === item.parent ? "mail" : "attachment"))
    }
    if (hit) box.append(element("p", "why", "Почему найдено — " + hit.reason))
    box.append(element("p", "source", source))
    box.scrollTop = 0
  } catch (error) {
    if (id === previewId) box.textContent = error.message
  }
}

function resetFilters() {
  filters = {...defaults}
  kind = "all"
  $("filterDialog").close()
  showFilters()
  run()
}

document.querySelectorAll("[data-icon]").forEach(node => node.replaceWith(icon(node.dataset.icon)))
document.querySelectorAll("[data-close]").forEach(btn => btn.onclick = () => btn.closest("dialog").close())
document.querySelectorAll("[data-page]").forEach(btn => btn.onclick = () => navigate(btn.dataset.page))
document.querySelector(".brand").onclick = e => { e.preventDefault(); navigate("search") }
$("settings").onclick = () => { $("accountNotice").textContent = ""; $("account").showModal() }
$("login").onsubmit = e => { e.preventDefault(); token = $("token").value.trim(); connect() }
$("logout").onclick = () => location.reload()
$("search").onsubmit = e => { e.preventDefault(); run(true) }
$("query").oninput = () => $("clear").hidden = !$("query").value
$("clear").onclick = () => {
  request++
  controller?.abort()
  query = $("query").value = ""
  data = null
  $("results").removeAttribute("aria-busy")
  render()
  $("query").focus()
}
$("filters").onclick = () => {
  for (const key of ["since","until","sender"]) form[key].value = filters[key]
  form.direct.checked = filters.direct
  form.until.min = form.since.value
  $("filterDialog").showModal()
}
form.since.onchange = () => form.until.min = form.since.value
$("filterForm").onsubmit = e => {
  e.preventDefault()
  filters = {sender: form.sender.value.trim(), since: form.since.value, until: form.until.value, direct: form.direct.checked}
  $("filterDialog").close()
  showFilters()
  run(true)
}
$("reset").onclick = resetFilters
$("order").onchange = e => {
  $("orderText").textContent = e.target.selectedOptions[0].text
  run()
}
$("back").onclick = () => read(...trail.pop())
$("reader").onclose = () => {
  previewId++
  $("preview").replaceChildren()
  previewText = ""
  trail = []
}
$("copy").onclick = async () => {
  try {
    await navigator.clipboard.writeText(previewText)
    $("readKind").textContent = "Текст скопирован"
  } catch {
    $("readKind").textContent = "Выделите и скопируйте текст вручную"
  }
}
$("more").onclick = () => run(false, true)
$("reindex").onclick = async () => {
  $("reindex").disabled = true
  $("accountNotice").textContent = "Обновляем индекс…"
  try {
    await api("/v1/reindex", {})
    bookmarks.clear()
    info = await api("/v1/info")
    updateStatus()
    $("accountNotice").textContent = "Индекс обновлён. Закладки предыдущего снимка очищены."
    await run()
  } catch (error) {
    $("accountNotice").textContent = error.message
  } finally {
    $("reindex").disabled = false
  }
}
document.onkeydown = e => {
  if (e.key === "/" && !document.querySelector("dialog[open]") && e.target.tagName !== "INPUT") {
    e.preventDefault()
    navigate("search")
    $("query").select()
  }
}

try {
  demo = (await api("/ui-mode")).demo
  if (demo) await connect()
  else lock()
} catch (error) {
  blank("Нет подключения", error.message, "refresh", () => location.reload(), "Обновить")
}
