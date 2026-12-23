import { mount } from "svelte";
import "./app.css";
import "./report/report.css";
import { reportData } from "./report/data";
import ReportApp from "./report/ReportApp.svelte";

mount(ReportApp, { target: document.getElementById("report")!, props: reportData() });
