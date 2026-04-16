
import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

document.addEventListener("visibilitychange", () => {
    if (document.hidden) return;
    document.querySelectorAll("video[data-csyx]").forEach(v => {
        if (v.src && v.paused && v._csyx_should_play) v.play().catch(() => {});
    });
});

app.registerExtension({
    name: "B站-此生已陷.视频加载",
    async beforeRegisterNodeDef(nodeType, nodeData, appInstance) {
        if (nodeData.name !== "B站-此生已陷-视频加载节点") return;

        function forwardToCanvas(e) {
            e.preventDefault(); e.stopPropagation();
            const cvs = app?.canvas?.canvas;
            if (!cvs) return;
            if (e instanceof WheelEvent) cvs.dispatchEvent(new WheelEvent(e.type, e));
            else cvs.dispatchEvent(new MouseEvent(e.type, e));
        }

        function ensureUploadButton(node) {
            if (node._csyx_upload_btn) return;
            const w = node.addWidget("button", "选择视频上传", null, () => {
                const fi = document.createElement("input");
                fi.type = "file"; fi.accept = "video/*";
                fi.onchange = async () => {
                    if (!fi.files || !fi.files.length) return;
                    try {
                        const body = new FormData();
                        body.append("image", fi.files[0]); body.append("subfolder", ""); body.append("type", "input");
                        const resp = await api.fetchApi("/upload/image", { method: "POST", body });
                        if (resp.status === 200) {
                            const data = await resp.json(); const fname = data.name;
                            const vw = node.widgets?.find(w => w.name === "视频");
                            if (vw) {
                                const lr = await api.fetchApi("/csyx/video_list", { method: "GET" });
                                if (lr.status === 200) { vw.options.values = (await lr.json()).files || [fname]; }
                                else { if (!vw.options.values.includes(fname)) { vw.options.values.push(fname); vw.options.values.sort(); } }
                                vw.value = fname;
                            }
                            const src = api.apiURL("/view?" + new URLSearchParams({ filename: fname, subfolder: "", type: "input", format: "video/mp4" }).toString());
                            ensureVideoWidget(node); setVideoSrc(node, src);
                        }
                    } catch(e) { console.error("[B站-此生已陷] 上传失败:", e); alert("视频上传失败: " + e.message); }
                };
                fi.click();
            });
            w._csyx_orig_type = w.type; node._csyx_upload_btn = w;
        }

        function ensureVideoWidget(node) {
            if (node._csyx_video) return;
            const el = document.createElement("video");
            el.setAttribute("data-csyx", "1");
            el.loop = true; el.autoplay = true; el.playsInline = true; el.muted = true; el.crossOrigin = "anonymous";
            Object.assign(el.style, { width: "100%", display: "block", background: "transparent", objectFit: "contain", outline: "none", border: "none", borderRadius: "4px", margin: "0", padding: "0" });
            node._csyx_video = el; node._csyx_ar = 16/9; node._csyx_visible = true;
            el.addEventListener("loadedmetadata", () => { if (el.videoWidth && el.videoHeight) { node._csyx_ar = el.videoWidth / el.videoHeight; adjustHeight(node); } });
            el.addEventListener("mouseenter", () => { if (el._csyx_should_play && el.src) el.muted = false; });
            el.addEventListener("mouseleave", () => { el.muted = true; });
            ["wheel"].forEach(ev => el.addEventListener(ev, forwardToCanvas, { passive: false }));
            ["mousedown","mouseup","click","dblclick"].forEach(ev => el.addEventListener(ev, forwardToCanvas));
            el.addEventListener("contextmenu", (e) => {
                e.preventDefault(); e.stopPropagation();
                if (app?.canvas) app.canvas.processContextMenu(node, e);
            });
            const w = node.addDOMWidget("csyx_video", "custom", el, { serialize: false, hideOnZoom: false, getValue() { return null; }, setValue() {} });
            node._csyx_widget = w;
            if (w.element && w.element !== el) {
                w.element.addEventListener("wheel", forwardToCanvas, { passive: false });
                w.element.addEventListener("mousedown", forwardToCanvas);
            }
        }

        function setVideoSrc(node, src) {
            if (!node._csyx_video || !src) return;
            node.properties = node.properties || {}; node.properties._csyx_src = src;
            const el = node._csyx_video; el.src = src; el.muted = true; el.load(); el._csyx_should_play = true; el.play().catch(() => {});
        }

        function adjustHeight(node) {
            const curW = node.size?.[0] || 300; let wh = 0;
            for (const wgt of (node.widgets || [])) { if (wgt === node._csyx_widget) continue; if (wgt.type === "hidden") continue; wh += (wgt.computedHeight || 22) + 4; }
            const hdr = (typeof LiteGraph !== "undefined" && LiteGraph.NODE_TITLE_HEIGHT) || 26;
            let vh = Math.max(80, (curW - 16) / (node._csyx_ar || 16/9));
            node.setSize([curW, hdr + wh + vh + 20]);
            node.graph?.setDirtyCanvas?.(true, true); app?.graph?.setDirtyCanvas?.(true, true);
        }

        function updateWidgetVisibility(node) {
            const bt = node.widgets?.find(w => w.name === "批量模式"); const isBatch = bt ? bt.value : false;
            const bOnly = ["文件夹路径","视频编号","索引模式"]; const sOnly = ["视频","选择视频上传"];
            for (const wgt of (node.widgets || [])) {
                if (bOnly.includes(wgt.name)) { if (isBatch) wgt.type = wgt._csyx_orig_type || wgt.type; else { if (!wgt._csyx_orig_type) wgt._csyx_orig_type = wgt.type; wgt.type = "hidden"; } }
                else if (sOnly.includes(wgt.name)) { if (!isBatch) wgt.type = wgt._csyx_orig_type || wgt.type; else { if (!wgt._csyx_orig_type) wgt._csyx_orig_type = wgt.type; wgt.type = "hidden"; } }
            }
            adjustHeight(node);
        }

        const origCreated = nodeType.prototype.onNodeCreated;
        nodeType.prototype.onNodeCreated = function() {
            if (origCreated) origCreated.apply(this, arguments); const node = this;
            setTimeout(() => {
                for (const wgt of (node.widgets || [])) wgt._csyx_orig_type = wgt.type;
                const bt = node.widgets?.find(w => w.name === "批量模式");
                if (bt) { const oc = bt.callback; bt.callback = function(v) { if (oc) oc.call(this, v); updateWidgetVisibility(node); }; }
                const vs = node.widgets?.find(w => w.name === "视频");
                if (vs) { const oc2 = vs.callback; vs.callback = function(v) { if (oc2) oc2.call(this, v); if (v && v !== "无视频文件") { const src = api.apiURL("/view?" + new URLSearchParams({ filename: v, subfolder: "", type: "input", format: "video/mp4" }).toString()); ensureVideoWidget(node); setVideoSrc(node, src); } }; }
                ensureUploadButton(node); ensureVideoWidget(node); updateWidgetVisibility(node);
            }, 50);
        };

        const origExec = nodeType.prototype.onExecuted;
        nodeType.prototype.onExecuted = function(message) {
            if (origExec) origExec.apply(this, arguments); if (!message) return;
            if (message.actual_index !== undefined) { const w = this.widgets?.find(w => w.name === "视频编号"); if (w) w.value = message.actual_index[0]; }
            ensureUploadButton(this); ensureVideoWidget(this);
            if (message.direct_preview && message.direct_preview.length > 0) {
                const i = message.direct_preview[0];
                const src = api.apiURL("/view?" + new URLSearchParams({ filename: i.filename, subfolder: i.subfolder || "", type: i.type || "input", format: "video/mp4" }).toString());
                this.properties = this.properties || {};
                this.properties._csyx_src = src;
                if (i.width) this._csyx_vw = i.width;
                if (i.height) this._csyx_vh = i.height;
                if (i.fps) this._csyx_vfps = i.fps;
                if (i.frames) this._csyx_vframes = i.frames;
                setVideoSrc(this, src);
            }
            if (message.video && message.video.length > 0) {
                const v = message.video[0];
                const src = api.apiURL("/view?" + new URLSearchParams(typeof v === "string" ? { filename: v, subfolder: "", type: "temp", format: "video/mp4" } : { filename: v.filename, subfolder: v.subfolder || "", type: v.type || "temp", format: "video/mp4" }).toString());
                this.properties = this.properties || {}; this.properties._csyx_src = src;
                if (typeof v === "object" && v) {
                    if (v.width) this._csyx_vw = v.width;
                    if (v.height) this._csyx_vh = v.height;
                    if (v.fps) this._csyx_vfps = v.fps;
                    if (v.frames) this._csyx_vframes = v.frames;
                }
                setVideoSrc(this, src);
            }
            adjustHeight(this);
        };

        const origConf = nodeType.prototype.onConfigure;
        nodeType.prototype.onConfigure = function(config) {
            if (origConf) origConf.apply(this, arguments); const node = this;
            setTimeout(() => {
                for (const wgt of (node.widgets || [])) { if (!wgt._csyx_orig_type) wgt._csyx_orig_type = wgt.type; }
                ensureUploadButton(node); ensureVideoWidget(node); updateWidgetVisibility(node);
                if (node.properties?._csyx_src) setVideoSrc(node, node.properties._csyx_src);
                adjustHeight(node);
            }, 300);
        };

        const origDraw = nodeType.prototype.onDrawForeground;
        nodeType.prototype.onDrawForeground = function(ctx) {
            if (origDraw) origDraw.apply(this, arguments);
            const el = this._csyx_video; const src = this.properties?._csyx_src;
            if (!el || !src) return;
            if (!el.src || el.src === "" || el.src === location.href) { el.src = src; el.load(); el._csyx_should_play = true; el.play().catch(() => {}); }
        };

        const origExtra = nodeType.prototype.getExtraMenuOptions;
        nodeType.prototype.getExtraMenuOptions = function(_, options) {
            if (origExtra) origExtra.apply(this, arguments);
            const vw = this._csyx_vw, vh = this._csyx_vh, vfps = this._csyx_vfps, vframes = this._csyx_vframes;
            const parts = [];
            if (vw && vh) parts.push(vw + "x" + vh);
            if (vfps) parts.push(vfps + "fps");
            if (vframes) parts.push(vframes + "frames");
            if (parts.length > 0) {
                options.unshift({ content: parts.join("@"), disabled: true });
            }
        };
    }
});
