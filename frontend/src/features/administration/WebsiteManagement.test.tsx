import { render, screen, fireEvent, waitFor, within } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { WebsiteManagement } from "./WebsiteManagement";
import { apiRequestLive } from "@/lib/api/client";

vi.mock("@/lib/api/client",()=>({apiRequestLive:vi.fn()}));
vi.mock("@/features/iam/authContextHelpers",()=>({useAuth:()=>({user:{effective_permissions:[
  {module_code:"FR-WEB",resource_code:"settings",action:"configure"},
  {module_code:"FR-WEB",resource_code:"settings",action:"view"},
  {module_code:"FR-WEB",resource_code:"page",action:"approve"}
]}})}));
beforeEach(()=>{vi.resetAllMocks();vi.mocked(apiRequestLive).mockImplementation(async(path, options)=>{
  const data=path.includes("targets/")?{departments:[],doctors:[]}:path.includes("settings/")?{}:
    options?.method==="POST"?{id:"site-id",kind:"site",key:"site",draft:JSON.parse(String(options.body)).content,published:null,archived:false,version:1}: [];
  return {data,meta:{request_id:null,timestamp:"",pagination:null},links:null};
});});
describe("website management",()=>{
  it("saves site content through the live API",async()=>{
    render(<WebsiteManagement/>);
    fireEvent.click(await screen.findByRole("button",{name:"Website"}));
    fireEvent.click(await screen.findByRole("button",{name:"Homepage"}));
    fireEvent.change(await screen.findByLabelText("Homepage heading"),{target:{value:"Synthetic heading"}});
    expect(within(screen.getByRole("complementary")).getByText("Synthetic heading")).toBeTruthy();
    expect(vi.mocked(apiRequestLive).mock.calls.some(([,o])=>o?.method==="POST")).toBe(false);
    fireEvent.click(screen.getByRole("button",{name:"Save draft"}));
    await waitFor(()=>expect(screen.getByText("Draft saved.")).toBeTruthy());
    expect(vi.mocked(apiRequestLive).mock.calls.some(([p,o])=>p.includes("admin/presentations/")&&o?.method==="POST")).toBe(true);
  });
});
