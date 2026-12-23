        for r_num, mode in req_map.items():
            try:
                page.goto("https://www.vl.ru" + "/off/blackout/" + str(r_num), wait_until="networkidle", timeout=30000)
                page.wait_for_timeout(1200)
                full_txt = page.evaluate("() => document.body.innerText || ''")
                lines = [ln.strip() for ln in full_txt.split("\n") if ln.strip()]

                kind = "cold"
                for ln in lines[:12]:
                    if "отключение" in ln.lower():
                        kind = detect_kind(ln)
                        break

                st_at = parse_vl_dt(full_txt, is_end=False)
                en_at = 0
                if "неизвестно" not in full_txt.lower():
                    m_end = re.search(r"(?:по|до)\s+(\d{1,2}\s+[а-яё]{3,}\.?\s*\d{1,2}:\d{2}|\d{1,2}:\d{2})", full_txt.lower())
                    if m_end:
                        en_at = parse_vl_dt(m_end.group(0), is_end=True)

                reason, org = "Аварийно-восстановительные работы", "—"
                for idx, ln in enumerate(lines):
                    if "диспетчер" in ln.lower() or "источник данных" in ln.lower():
                        if idx >= 2 and len(lines[idx - 2]) > 8: reason = lines[idx - 2]
                        if idx >= 1 and len(lines[idx - 1]) > 2: org = lines[idx - 1]
                        break

                uniq_addrs = []
                seen_a = set()
                in_addrs = False
                cur_dist = "Ленинский район"
                street_re = re.compile(r"^([А-ЯЁA-Z0-9][А-ЯЁа-яёA-Za-z0-9\s\.\-\"«»]+?(?:ул\.|пер\.|пр-кт|б-р|пл\.|наб\.|ш\.|туп\.|о\.|мкр\.|пос\.))\s+(.+)$")

                for ln in lines:
                    if re.match(r"^Адреса\s*\(\d+\)", ln):
                        in_addrs = True
                        continue
                    if not in_addrs:
                        continue
                    if any(x in ln.lower() for x in ["сообщить об отключении", "vl.ru", "все права защищены", "показать на карте"]):
                        break
                    if "район" in ln.lower() and len(ln) < 45:
                        cur_dist = re.sub(r"\(\d+\)", "", ln).strip()
                        continue
                    m_st = street_re.match(ln)
                    if m_st:
                        st_name = m_st.group(1).strip()
                        nums_part = m_st.group(2).strip()
                        for num in [x.strip(" ,;") for x in nums_part.split(",") if x.strip(" ,;")]:
                            if len(num) <= 12 and re.match(r"^\d", num):
                                full_a = f"{st_name} {num}"
                                if full_a.lower() not in seen_a:
                                    seen_a.add(full_a.lower())
                                    uniq_addrs.append({"addr": full_a, "district": cur_dist})

                print(f"Req {r_num} ({kind}): {len(uniq_addrs)} addrs")

                for item in uniq_addrs:
                    a_low = item["addr"].lower()
                    h_obj = house_by_addr.get(a_low)
                    if not h_obj:
                        h_obj = {"id": f"HC_REAL_{int(time.time()*1000)}_{len(house_by_addr)}", "addr": item["addr"], "district": item["district"], "subs": 55}
                        res = sb_req("vl_houses", "POST", h_obj)
                        if res: house_by_addr[a_low] = h_obj
                        else: continue

                    if (h_obj["id"], kind) in manual_busy:
                        continue

                    oid = f"O_REAL_{r_num}_{h_obj['id']}"
                    active_real_ids.add(oid)
                    payload = {
                        "id": oid, "house_id": h_obj["id"], "addr": h_obj["addr"], "district": h_obj["district"],
                        "kind": kind, "reason": reason[:200], "org": org[:140],
                        "req_num": f"№{r_num}", "status": mode,
                        "started_at": st_at, "end_at": en_at, "is_mass": len(uniq_addrs) > 1
                    }
                    ex_row = next((o for o in cur_out if o["id"] == oid), None)
                    if ex_row:
                        sb_req(f"vl_outages?id=eq.{urllib.parse.quote(oid)}", "PATCH", {
                            "status": mode, "end_at": en_at, "reason": reason[:200], "org": org[:140]
                        })
                    else:
                        sb_req("vl_outages", "POST", payload)
            except Exception as e:
                print("Req err:", r_num, e)
