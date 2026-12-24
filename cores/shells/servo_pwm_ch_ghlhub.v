// Shell for the servo_pwm_ch core of github.com/GhlHub/servo_pwm (Apache-2.0), core unchanged. One hobby servo channel: a pulse of 0 to
// 2,040 us every 20 ms, in steps of 8 us, at clk = 1 MHz. The last byte on in_* sets the pulse, 0 gives none.
// An awkward one: the core drives its pin through a vendor output buffer (OBUFT), which needs a model or a map.
// Pins: pwm = uo_out[0].
`default_nettype none

module servo_pwm_ch_ghlhub (
    input  wire       clk,
    input  wire       rst,
    input  wire [7:0] uio_in,
    output wire [7:0] uio_out,
    output wire [7:0] uio_oe,
    input  wire [4:0] ui_in,
    output wire [5:0] uo_out,
    input  wire [7:0] in_data,
    input  wire       in_valid,
    output wire       in_ready,
    output wire [7:0] out_data,
    output wire       out_valid,
    input  wire       out_ready
);
    wire        pwm;
    reg  [7:0]  width;
    reg  [14:0] count;
    wire        frame = count == 15'd19999;

    always @(posedge clk)
        if (rst) begin
            width <= 8'd0;
            count <= 15'd0;
        end else begin
            if (in_valid) width <= in_data;
            count <= frame ? 15'd0 : count + 15'd1;
        end

    servo_pwm_ch core (
        .clk              (clk),
        .rst              (rst),
        .ch_en            (1'b1),
        .io_enb           (1'b0),
        .ch_pulse_width_ui({1'b0, width, 3'b000}),
        .pulse_sof        (frame),
        .pulse_ui         (1'b1),
        .ch_active        (),
        .ch_pwm_pin       (pwm)
    );

    assign in_ready = 1'b1;
    assign uo_out   = {5'b00000, pwm};
    assign uio_out = 8'h00;
    assign uio_oe  = 8'h00;
    assign out_data  = 8'h00;
    assign out_valid = 1'b0;
endmodule

`default_nettype wire
