# Properties

The Properties page holds the company's projects, the phases inside each project, and the plots that customers buy. It also holds project milestones.

## Who can use this page

| Action | Who can do it |
|---|---|
| View projects, plots and plot details | Most staff roles, plus Project Manager |
| Add or edit projects and plots, delete plots, create reservations | Management, Admin, Super Admin |
| Delete a project | Management, Admin, Super Admin, and only when it has no plots |
| View milestones | Most staff roles, plus Project Manager and Contractor |
| Add, edit or delete milestones | Management, Admin, Super Admin |

## Open the Properties page

1. Click **Properties** in the side menu.
2. The page shows the number of projects, total plots and available plots.
3. Use the project filter, the status filter and the search box to narrow the list.
4. Project rows show the phase badges. A phase marked **Sold Out** has no plots left.
5. Plot rows show the plot number, project, size, price and status.

## Understand the structure

- A **project** is a society or building, for example a named housing scheme.
- A **phase** is a part of a project, for example Phase 1 or Phase 2. A project must have at least one phase unless its status is **Coming Soon**.
- A **plot** belongs to one project and, when the project has phases, to one phase.
- A **block** is a smaller group inside a project, for example Block A.

## Project statuses

| Status | Meaning |
|---|---|
| Coming Soon | Announced but not open for booking. This is the only status allowed with no phases. |
| Booking Open | Plots can be sold and bookings can be created. |
| Under Construction | Work is in progress. |
| Completed | The project is finished. |
| Inactive | The project is no longer used. |

## Add a project

1. Click **Properties**.
2. Click **+ Add Project**.
3. Fill in the project name, description, location, total plots and status.
4. In the **Phases** section, click **+ Add Phase** for each phase.
5. For each phase, enter:

| Field | What to enter |
|---|---|
| Phase number | A number such as 1, 2 or 3. It must be unique inside the project. |
| Phase name | A clear name such as Phase 1 or Garden Phase. |
| Description | Optional short description. |
| Launch date | Optional. |
| Total plots | How many plots the phase can hold. Must be more than zero. |
| Price per marla | The base price for one marla in this phase. Must be more than zero. |
| Status | Coming Soon, Booking Open or Inactive. |

6. The project total plots are filled from the phase totals once phases exist.
7. Click **Save**.

### Phase rules

- A phase number cannot be repeated inside the same project.
- A phase with plots or bookings cannot be removed.
- If the project status is Completed or Inactive, its phases cannot be Booking Open.
- The system stops you from creating more plots in a phase than the phase total.

## Add a plot

1. Click **Properties**.
2. Click **+ Add Plot**.
3. Fill in the plot details.

| Field | What to enter |
|---|---|
| Project | Choose the project. |
| Phase | Choose the phase. This is required when the project has phases. |
| Block | Optional. For example A, B or C. |
| Street number | Optional. |
| Plot number | Required. It must be unique inside the project and block. |
| Plot type | Residential, Commercial or Industrial. |
| Size unit | Marla or Square Yards. |
| Size value | The size in the chosen unit. Must be more than zero. |
| Price | The sale price. The form may fill it from the phase price per marla. You may enter a different price. |
| Holding deposit | The token amount needed to hold the plot. Must be more than zero and cannot be more than the price. |
| Status | On a new plot you can choose Available, On Hold or Reserved. Booked, Sold and Cancelled are set by the booking and payment flow. |
| Corner plot | Tick if the plot is on a corner. |
| Park facing | Tick if the plot faces a park. |
| Facing direction | Optional. North, South, East, West or a diagonal. |
| Features | Optional. Choose any listed features. |
| Description | Optional notes. |

4. Click **Save Plot**.

### Price rules

- If the phase has a price per marla, the system can calculate the plot price from the size.
- If you type a different price, the plot keeps that price. The phase price will not overwrite it later.
- A booking cannot be made below the plot total cost. The total cost is the plot price plus development, lease and other charges.

### Plot size and charges

The system stores the size in both Marla and square feet. You enter one unit and the system converts it.

A plot can also have:

- Development charge
- Lease charge
- Other charges

These charges are added to the plot price for the booking total cost. They are shown on the booking page.

## Plot statuses

| Status | Meaning |
|---|---|
| Available | The plot can be reserved or booked. |
| Reserved | A token or reservation is holding the plot. |
| On Hold | The plot is held for internal reasons. |
| Booked | A booking exists. |
| Sold | The plot has been sold. |
| Cancelled | A previous booking was cancelled. |

## Edit or delete a plot

1. Open the plot from the Properties list.
2. Use **Edit** to change the details.
3. Use **Delete** to remove the plot.

A plot that is Booked or Sold cannot be edited. A plot with bookings or reservations cannot be deleted. Mark it inactive or cancel the booking instead.

A project with plots cannot be deleted. Remove or move the plots first, or mark the project inactive.

## Reserve a plot

A reservation holds a plot for a customer for a short time before a full booking.

1. Open the reservation page from the link your administrator provides. The current Properties page may not show a **Reserve** button.
2. Choose the customer.
3. Choose an available plot.
4. Enter the token amount. It must be more than zero.
5. Choose the expiry date and time.
6. Click **Reserve**.

The plot becomes **Reserved**. Follow up before the expiry date. To complete the sale, create a booking for the customer and plot. If the customer does not continue, ask an administrator to cancel the reservation and release the plot.

**Important:** The system does not release an expired reservation automatically. The plot stays **Reserved** until someone cancels the reservation or creates the booking. Follow up so the plot is not held longer than agreed.

## Project milestones

Milestones show construction progress.

1. Click **Milestones** in the side menu.
2. Use the project filter to narrow the list.
3. Click **+ Add Milestone** to create one.
4. Fill in the project, title, description, start date, target date, milestone type, completion percent, progress date, status and order.
5. Click **Save**.

Project Manager and Contractor roles can view the milestones list but cannot change milestones. Opening a milestone detail page is limited to Management and above.

## Good habits

- Add phases before plots.
- Check the phase capacity before adding a plot.
- Use a clear plot number and block. Duplicate numbers cause errors.
- Set a realistic holding deposit. The booking form will not accept a smaller advance.
- Keep the project status up to date so sales staff know what is open.


---

<!-- guide-nav -->
Previous: [Customers](02-customers.md) | [Guide home](README.md) | Next: [Bookings](04-bookings.md)
