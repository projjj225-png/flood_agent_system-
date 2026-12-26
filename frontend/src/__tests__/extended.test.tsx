import {expect,it} from "vitest"
import {renderToStaticMarkup} from "react-dom/server"
import {ExtendedEvaluation} from "../ExtendedEvaluation"
import report from "../extended-summary.json"

it("presents isolated results, paired decision counts and the downloadable CSV",()=>{
 const text=renderToStaticMarkup(<ExtendedEvaluation/>)
 for(const field of ["Research Evaluation","Confusion matrix","Trust degradation","Permission revocation","Disaster lifecycle","EXTENDED_RESEARCH.csv"])expect(text).toContain(field)
 for(const method of report.methods)expect(method.matrix.flat().reduce((a,b)=>a+b,0)).toBe(report.decisions)
})
