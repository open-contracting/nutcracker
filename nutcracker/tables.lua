-- Write tables as HTML, whose cells' text is written as the plain writer writes the rest of the document.
-- https://github.com/open-contracting/nutcracker/issues/15

local function plain(blocks)
  return (pandoc.write(pandoc.Pandoc(blocks), "plain", {wrap_text = "none"}):gsub("%s+$", ""))
end

local function raw(blocks)
  return {pandoc.RawBlock("html", plain(blocks))}
end

local function rows(list)
  for _, row in ipairs(list) do
    for _, cell in ipairs(row.cells) do
      cell.contents = raw(cell.contents)
    end
  end
end

local function Table(t)
  rows(t.head.rows)
  rows(t.foot.rows)
  for _, body in ipairs(t.bodies) do
    rows(body.head)
    rows(body.body)
  end
  if #t.caption.long > 0 then
    t.caption.long = raw(t.caption.long)
  end
  -- Without widths, the writer omits <colgroup>.
  for i, spec in ipairs(t.colspecs) do
    t.colspecs[i] = {spec[1], pandoc.ColWidthDefault}
  end
  local text = pandoc.write(pandoc.Pandoc({t}), "html", {wrap_text = "none"})
  return pandoc.Plain({pandoc.RawInline("plain", (text:gsub(' class="[^"]*"', ""):gsub(' style="[^"]*"', "")))})
end

-- Footnotes are numbered and written at the end here, as the writer would number those in each table from 1.
function Pandoc(doc)
  local notes = {}
  doc = doc:walk({
    traverse = "topdown",
    Note = function(note)
      table.insert(notes, note)
      return pandoc.Str("[" .. #notes .. "]"), false
    end,
  })
  doc = doc:walk({Table = Table})
  if #notes > 0 then
    -- The writer writes a note reference, then a blank line, before the notes.
    doc.blocks:insert(pandoc.Plain({pandoc.RawInline("plain", plain({pandoc.Plain(notes)}):match("^[^\n]*\n\n(.*)$"))}))
  end
  return doc
end
