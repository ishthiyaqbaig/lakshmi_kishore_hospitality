import { render, screen, waitFor } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { DynamicPublicCare as PublicCare } from "./DynamicPublicCare";
import { apiRequestLive } from "@/lib/api/client";

vi.mock("@/lib/api/client", () => ({ apiRequestLive: vi.fn() }));
const overview = {
  hospital: { hospital_name:"Synthetic Hospital", address_line:"Test Road", district:"Test", state:"Test",
    pin_code:"",contact_number:"",emergency_number:"",email:"",website:"" },
  settings: {public_enquiries_enabled:false,public_appointment_requests_enabled:false},
  navigation_pages: [], featured_services: [],
  presentation: {site:{hero_title:"Published heading"},departments:[],doctors:[],announcements:[]}
};
beforeEach(()=>vi.resetAllMocks());
describe("public website integration",()=>{
  it("renders the published API response and refreshes it on a new visit",async()=>{
    vi.mocked(apiRequestLive).mockResolvedValueOnce({data:overview,meta:{request_id:null,timestamp:"",pagination:null},links:null})
      .mockResolvedValueOnce({data:{...overview,presentation:{...overview.presentation,site:{hero_title:"Updated heading"}}},meta:{request_id:null,timestamp:"",pagination:null},links:null});
    const first=render(<MemoryRouter><PublicCare/></MemoryRouter>);
    expect(await screen.findByRole("heading",{name:"Published heading"})).toBeTruthy();
    first.unmount();
    render(<MemoryRouter><PublicCare/></MemoryRouter>);
    expect(await screen.findByRole("heading",{name:"Updated heading"})).toBeTruthy();
  });
  it("shows the original landing page when the API selects the legacy default",async()=>{
    vi.mocked(apiRequestLive).mockResolvedValue({data:{legacy_defaults:true},meta:{request_id:null,timestamp:"",pagination:null},links:null});
    render(<MemoryRouter><PublicCare/></MemoryRouter>);
    expect(await screen.findByRole("heading",{name:/Exceptional care/})).toBeTruthy();
  });
  it("shows an error without fabricated content when the API fails",async()=>{
    vi.mocked(apiRequestLive).mockRejectedValue(new Error("offline"));
    render(<MemoryRouter><PublicCare/></MemoryRouter>);
    expect(await screen.findByRole("alert")).toBeTruthy();
    await waitFor(()=>expect(screen.queryByText("Published heading")).toBeNull());
  });
});
