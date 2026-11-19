window.__ModuleLoader__.load({
  id: "dsh-web-browser",
  factory: (require) => {
    const React = require("react");
    const { jsx, jsxs } = require("react/jsx-runtime");
    const NS = "dsh-web-browser";
    const PANEL_ID = "dsh-web-browser";

    function browserSrc() {
      const match = location.pathname.match(/^\/user\/[^/]+\//);
      const prefix = match ? match[0] : "/";
      const path = `${prefix.slice(1)}browser/websockify`;
      return `${prefix}browser/vnc.html?autoconnect=1&resize=scale&path=${encodeURIComponent(path)}`;
    }

    function Panel() {
      return jsx("iframe", {
        title: "浏览器",
        src: browserSrc(),
        style: { border: 0, width: "100%", height: "100%" },
      });
    }

    function Icon() {
      return jsx("svg", {
        "aria-hidden": "true",
        width: "16",
        height: "16",
        viewBox: "0 0 16 16",
        fill: "none",
        children: [
          jsx("circle", {
            cx: "8",
            cy: "8",
            r: "5.5",
            stroke: "currentColor",
          }),
          jsx("path", {
            d: "M2.5 8h11M8 2.5c-2 2-2 9 0 11M8 2.5c2 2 2 9 0 11",
            stroke: "currentColor",
          }),
        ],
      });
    }

    const module = { exports: {} };
    module.exports.inject = ["slots", "locale"];
    module.exports.apply = (ctx) => {
      ctx.locale.register(NS, {
        zh: { panel: "浏览器" },
        en: { panel: "Browser" },
      });
      const t = ctx.locale.bind(NS);
      ctx.slots.register(
        { name: "main", key: PANEL_ID, locale: NS },
        Panel,
      );
      ctx.slots.inject("sidebar.panellist", () =>
        ctx.slots.register(
          {
            name: "sidebar.panellist",
            id: PANEL_ID,
            order: 40,
            locale: NS,
            label: () => t("panel"),
          },
          Icon,
        ),
      );
    };
    return module.exports;
  },
});
